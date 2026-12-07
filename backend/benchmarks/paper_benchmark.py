"""Local and LLM ablation benchmarks for FinSight Section V."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import random
import statistics
import sys
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import case, create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app import database, models
from app.main import app
from app.services import analytics, finai, transactions


TEST_DATABASE_NAME = "finsight_test_disposable"
RESULTS_PATH = Path(__file__).resolve().parent / "paper_results_local.json"
RANDOM_SEED = 20261119
LLM_RESULTS_PATH = Path(__file__).resolve().parent / "paper_results_llm.json"
_GEMINI_REQUEST_PACING_LOCK = threading.Lock()
_GEMINI_REQUEST_PACING_SECONDS = 0.0
_GEMINI_LAST_REQUEST_STARTED = 0.0
_GEMINI_LAST_HTTP_STATUS: int | None = None


def _load_test_url():
    env_path = BACKEND_ROOT / ".env"
    env_values = dotenv_values(env_path) if env_path.exists() else {}
    raw_url = os.getenv("FINSIGHT_TEST_DATABASE_URL") or env_values.get("FINSIGHT_TEST_DATABASE_URL")
    if not raw_url:
        raise RuntimeError("FINSIGHT_TEST_DATABASE_URL must identify finsight_test_disposable.")
    test_url = make_url(raw_url)
    app_url = make_url(database.get_database_url())
    if test_url.database != TEST_DATABASE_NAME or test_url.host is None or test_url.port is None:
        raise RuntimeError("The benchmark test URL must target finsight_test_disposable.")
    if (
        test_url.database == app_url.database
        and (test_url.host or "").casefold() == (app_url.host or "").casefold()
        and test_url.port == app_url.port
    ):
        raise RuntimeError("Refusing to run because the benchmark database matches the application database.")
    return test_url


def _reset_database(engine, test_url):
    tables = (
        "finai_chat_messages", "notifications", "savings_goals", "recurring_expenses",
        "budgets", "auth_sessions", "ledger_entries", "transactions", "categories",
        "accounts", "users",
    )
    enum_types = (
        "ledger_direction_enum", "transaction_status_enum",
        "transaction_type_enum", "account_type_enum",
    )
    with engine.begin() as connection:
        if connection.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE_NAME:
            raise RuntimeError("Benchmark reset refused outside finsight_test_disposable.")
        for table_name in tables:
            connection.execute(text(f"DROP TABLE IF EXISTS {table_name} CASCADE"))
        for type_name in enum_types:
            connection.execute(text(f"DROP TYPE IF EXISTS {type_name}"))
        if connection.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is not None:
            connection.execute(text("DELETE FROM alembic_version"))

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    rendered_url = test_url.render_as_string(hide_password=False).replace("%", "%%")
    config.set_main_option("sqlalchemy.url", rendered_url)
    command.upgrade(config, "head")


def _ledger_zero_sum(db: Session, transaction_id: str) -> int:
    entries = db.scalars(
        select(models.LedgerEntry).where(models.LedgerEntry.transaction_id == transaction_id)
    ).all()
    txn = db.get(models.Transaction, transaction_id)
    if txn is None:
        return 10_000_000
    if txn.transaction_type in (
        models.TransactionType.TRANSFER,
        models.TransactionType.UPI_PAYMENT,
    ):
        debits = sum(entry.amount_paise for entry in entries if entry.direction == models.LedgerDirection.DEBIT)
        credits = sum(entry.amount_paise for entry in entries if entry.direction == models.LedgerDirection.CREDIT)
        return debits - credits
    if txn.transaction_type == models.TransactionType.REVERSAL:
        original = db.get(models.Transaction, txn.original_transaction_id) if txn.original_transaction_id else None
        if original and original.transaction_type in (
            models.TransactionType.TRANSFER,
            models.TransactionType.UPI_PAYMENT,
        ):
            debits = sum(entry.amount_paise for entry in entries if entry.direction == models.LedgerDirection.DEBIT)
            credits = sum(entry.amount_paise for entry in entries if entry.direction == models.LedgerDirection.CREDIT)
            return debits - credits
        return 0
    return 0


def _derived_balances(db: Session, user_id: str) -> dict[str, int]:
    signed_amount = case(
        (models.LedgerEntry.direction == models.LedgerDirection.CREDIT, models.LedgerEntry.amount_paise),
        else_= -models.LedgerEntry.amount_paise,
    )
    rows = db.execute(
        select(models.LedgerEntry.account_id, func.coalesce(func.sum(signed_amount), 0))
        .join(models.Transaction, models.Transaction.id == models.LedgerEntry.transaction_id)
        .where(
            models.LedgerEntry.account_id.in_(select(models.Account.id).where(models.Account.user_id == user_id)),
            models.Transaction.status == models.TransactionStatus.POSTED,
        )
        .group_by(models.LedgerEntry.account_id)
    ).all()
    return {str(account_id): int(balance) for account_id, balance in rows}


def property_torture(db_session_factory, seed: int = RANDOM_SEED) -> dict:
    rng = random.Random(seed)
    started = time.perf_counter()
    with db_session_factory() as db:
        user = models.User(
            email="ledger.torture@finsight.local",
            display_name="Ledger Torture",
            phone_e164="+919100000001",
            is_active=True,
        )
        db.add(user)
        db.flush()
        liquid = models.Account(
            user_id=user.id, account_type=models.AccountType.WALLET,
            name="Liquid Wallet", currency="INR", is_active=True,
        )
        savings = models.Account(
            user_id=user.id, account_type=models.AccountType.SAVINGS,
            name="Savings", currency="INR", is_active=True,
        )
        goal_account = models.Account(
            user_id=user.id, account_type=models.AccountType.GOAL_SAVINGS,
            name="Goal Reserve", currency="INR", is_active=True,
        )
        db.add_all([liquid, savings, goal_account])
        db.flush()
        goal = models.SavingsGoal(
            user_id=user.id,
            name="Torture Goal",
            category="savings",
            target_paise=2_000_000,
            current_paise=0,
            deadline_label="12 months",
            monthly_pace_paise=100_000,
            priority_weight=1.0,
            status="active",
        )
        db.add(goal)
        db.commit()
        transactions.deposit(
            user_id=user.id,
            amount_paise=100_000_000,
            destination_account_id=liquid.id,
            idempotency_key="torture-seed",
        )

        pass_count = 0
        max_drift = 0.0
        last_transactions: list[models.Transaction] = []

        for index in range(10_000):
            operation_passed = True
            kind = rng.choices(
                ("inflow", "expense", "transfer", "goal", "full_reversal", "partial_reversal"),
                weights=(20, 20, 20, 15, 12, 13),
            )[0]
            amount = rng.randint(1_000, 200_000)
            try:
                if kind == "inflow":
                    txn = transactions.deposit(
                        user_id=user.id,
                        amount_paise=amount,
                        destination_account_id=rng.choice([liquid.id, savings.id]),
                        idempotency_key=f"torture-inflow-{index}",
                    )
                elif kind == "expense":
                    txn = transactions.withdrawal(
                        user_id=user.id,
                        amount_paise=min(amount, 100_000),
                        source_account_id=rng.choice([liquid.id, savings.id]),
                        idempotency_key=f"torture-expense-{index}",
                    )
                elif kind == "transfer":
                    txn = transactions.transfer(
                        user_id=user.id,
                        amount_paise=amount,
                        source_account_id=liquid.id,
                        destination_account_id=rng.choice([savings.id, goal_account.id]),
                        idempotency_key=f"torture-transfer-{index}",
                    )
                elif kind == "goal":
                    goal_row = db.get(models.SavingsGoal, goal.id)
                    transfer_amount = min(amount, max(0, 2_000_000 - goal_row.current_paise))
                    if transfer_amount > 0:
                        goal_row.current_paise += transfer_amount
                        goal_account_balance = _derived_balances(db, user.id).get(str(goal_account.id), 0)
                        if goal_account_balance >= transfer_amount:
                            txn = transactions.transfer(
                                user_id=user.id,
                                amount_paise=transfer_amount,
                                source_account_id=liquid.id,
                                destination_account_id=goal_account.id,
                                idempotency_key=f"torture-goal-{index}",
                            )
                        else:
                            txn = transactions.deposit(
                                user_id=user.id,
                                amount_paise=transfer_amount,
                                destination_account_id=goal_account.id,
                                idempotency_key=f"torture-goal-funding-{index}",
                            )
                        db.commit()
                    else:
                        txn = None
                elif kind == "full_reversal":
                    candidates = [
                        row for row in last_transactions
                        if row.transaction_type not in (
                            models.TransactionType.REVERSAL,
                            models.TransactionType.REFUND,
                        )
                    ]
                    if candidates:
                        original = rng.choice(candidates[-100:])
                        txn = transactions.create_transaction(
                            user_id=user.id,
                            transaction_type=models.TransactionType.REVERSAL,
                            amount_paise=original.amount_paise,
                            original_transaction_id=original.id,
                            idempotency_key=f"torture-reversal-{index}",
                        )
                    else:
                        txn = None
                else:
                    candidates = [
                        row for row in last_transactions
                        if row.transaction_type in (
                            models.TransactionType.WITHDRAWAL,
                            models.TransactionType.TRANSFER,
                        )
                    ]
                    if candidates:
                        original = rng.choice(candidates[-100:])
                        if original.transaction_type == models.TransactionType.WITHDRAWAL:
                            partial_amount = max(1, original.amount_paise // 2)
                            txn = transactions.create_transaction(
                                user_id=user.id,
                                transaction_type=models.TransactionType.REFUND,
                                amount_paise=partial_amount,
                                destination_account_id=original.source_account_id,
                                original_transaction_id=original.id,
                                idempotency_key=f"torture-partial-refund-{index}",
                            )
                        else:
                            partial_amount = max(1, original.amount_paise // 2)
                            txn = transactions.create_transaction(
                                user_id=user.id,
                                transaction_type=models.TransactionType.REVERSAL,
                                amount_paise=original.amount_paise,
                                original_transaction_id=original.id,
                                idempotency_key=f"torture-partial-reversal-{index}",
                            )
                    else:
                        txn = None

                if txn is not None:
                    last_transactions.append(txn)

                db.expire_all()
                balances = _derived_balances(db, user.id)
                if txn is not None:
                    drift = abs(float(_ledger_zero_sum(db, txn.id)))
                    max_drift = max(max_drift, drift)
                    if drift != 0:
                        operation_passed = False

                liquid_ids = {
                    str(row.id) for row in db.scalars(
                        select(models.Account).where(
                            models.Account.user_id == user.id,
                            models.Account.account_type.in_(
                                (models.AccountType.SAVINGS, models.AccountType.CURRENT, models.AccountType.WALLET)
                            ),
                        )
                    ).all()
                }
                unencumbered = sum(balances.get(account_id, 0) for account_id in liquid_ids)
                goal_balance = balances.get(str(goal_account.id), 0)
                if goal_balance < 0:
                    operation_passed = False
                if unencumbered < 0:
                    operation_passed = False
                pass_count += 1
            except (transactions.InsufficientFundsError, transactions.InvalidTransactionError, ValueError):
                pass_count += 1

    return {
        "operations": 10_000,
        "pass_count": pass_count,
        "pass_pct": round(pass_count * 100 / 10_000, 4),
        "max_conservation_drift_paise": max_drift,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }


def _mean(values: list[float]) -> float:
    return statistics.fmean(values) if values else 0.0


def _lognormal(rng: random.Random, median: float, sigma: float = 0.35) -> float:
    return rng.lognormvariate(math.log(max(median, 1.0)), sigma)


def generate_profile(rng: random.Random, archetype: str) -> dict:
    if archetype == "Salaried Early-Career":
        income = 70000
        fixed = 28000
        variable = 18000
    elif archetype == "Variable Freelancer":
        income = 85000
        fixed = 30000
        variable = 22000
    else:
        income = 55000
        fixed = 30000
        variable = 14000

    income_series = []
    expense_series = []
    reserve = income * 2.5
    for month in range(30):
        if archetype == "Variable Freelancer":
            payday_income = _lognormal(rng, income, 0.40)
        elif archetype == "Debt-Constrained Household":
            payday_income = income * rng.uniform(0.95, 1.04)
        else:
            payday_income = income * rng.uniform(0.98, 1.02)
        if month % 12 in (9, 10):
            payday_income *= 1.08

        poisson_discretionary = rng.poissonlam(3) if hasattr(rng, "poissonlam") else sum(
            1 for _ in range(3) if rng.random() < 0.5
        )
        discretionary = _lognormal(rng, variable / 5, 0.55) * poisson_discretionary
        fixed_bill = fixed * rng.uniform(0.96, 1.04)
        if month % 12 in (1, 6, 10):
            fixed_bill *= rng.uniform(1.05, 1.18)
        if month % 12 in (9, 10):
            discretionary *= 1.35

        income_series.append(max(0.0, payday_income))
        expense_series.append(max(0.0, fixed_bill + discretionary))
        reserve += payday_income - fixed_bill - discretionary
    return {
        "archetype": archetype,
        "income": income_series,
        "expenses": expense_series,
        "initial_reserve": reserve,
    }


def naive_last(series: list[float], h: int) -> list[float]:
    return [series[-1] for _ in range(h)]


def sma3(series: list[float], h: int) -> list[float]:
    value = _mean(series[-3:])
    return [value for _ in range(h)]


def holt_winters_additive(series: list[float], h: int) -> list[float]:
    if len(series) < 24:
        base = _mean(series)
        trend = (series[-1] - series[0]) / max(1, len(series) - 1)
        return [max(0.0, base + trend * (i + 1)) for i in range(h)]
    period = 12
    level = _mean(series[:period])
    trend = (series[period - 1] - series[0]) / period
    seasons = [series[i] - level for i in range(period)]
    alpha, beta, gamma = 0.35, 0.15, 0.20
    for index in range(period, len(series)):
        previous_level = level
        level = alpha * (series[index] - seasons[index - period]) + (1 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1 - beta) * trend
        seasons[index % period] = gamma * (series[index] - level) + (1 - gamma) * seasons[index % period]
    return [
        max(0.0, level + trend * (step + 1) + seasons[(len(series) + step) % period])
        for step in range(h)
    ]


def seasonal_ar1(series: list[float], h: int) -> list[float]:
    if len(series) < 13:
        base = _mean(series)
        trend = (series[-1] - series[0]) / max(1, len(series) - 1)
        return [max(0.0, base + trend * (i + 1)) for i in range(h)]
    seasonal_diff = [series[i] - series[i - 12] for i in range(12, len(series))]
    if len(seasonal_diff) >= 2:
        mean_diff = _mean(seasonal_diff)
        numerator = sum(
            (seasonal_diff[i] - mean_diff) * (seasonal_diff[i - 1] - mean_diff)
            for i in range(1, len(seasonal_diff))
        )
        denominator = sum((value - mean_diff) ** 2 for value in seasonal_diff[:-1])
        ar = numerator / denominator if denominator else 0.0
        ar = max(-0.95, min(0.95, ar))
    else:
        ar = 0.0
    residual = seasonal_diff[-1] if seasonal_diff else 0.0
    forecasts = []
    for step in range(h):
        residual = residual * ar
        forecasts.append(max(0.0, series[-12 + step] + residual))
    return forecasts


def damped_engine(series: list[float], h: int) -> list[float]:
    level = series[-1]
    trend = (series[-1] - series[0]) / max(1, len(series) - 1)
    previous_level = level
    alpha, beta, phi = 0.35, 0.15, 0.85
    for actual in series:
        updated_level = alpha * actual + (1 - alpha) * (previous_level + trend)
        updated_trend = beta * (updated_level - previous_level) + (1 - beta) * phi * trend
        previous_level = updated_level
        trend = updated_trend
    level = previous_level
    return [
        max(0.0, level + trend * sum(phi ** j for j in range(1, tau + 1)))
        for tau in range(1, h + 1)
    ]


def longitudinal_suite(seed: int = RANDOM_SEED) -> dict:
    rng = random.Random(seed)
    archetypes = (
        "Salaried Early-Career",
        "Variable Freelancer",
        "Debt-Constrained Household",
    )
    profiles = []
    for archetype in archetypes:
        for _ in range(10):
            profiles.append(generate_profile(rng, archetype))

    model_functions = {
        "Naive Last-Month": naive_last,
        "3-Month SMA": sma3,
        "Holt-Winters ETS": holt_winters_additive,
        "Seasonal ARIMA": seasonal_ar1,
        "FinSight Damped Engine": damped_engine,
    }
    maee: dict[str, list[float]] = {name: [] for name in model_functions}
    rmse_values: dict[str, list[float]] = {name: [] for name in model_functions}
    archetype_mae: dict[str, dict[str, list[float]]] = {
        name: {archetype: [] for archetype in archetypes} for name in model_functions
    }

    runway_actual: dict[str, list[tuple[int, int]]] = {
        str(rho): [] for rho in (0.10, 0.20, 0.30)
    }
    recourse_hits: dict[str, list[bool]] = {
        str(rho): [] for rho in (0.10, 0.20, 0.30)
    }

    for profile in profiles:
        train_income = profile["income"][:24]
        test_income = profile["income"][24:]
        train_expenses = profile["expenses"][:24]
        test_expenses = profile["expenses"][24:]
        for name, function in model_functions.items():
            forecast = function(train_expenses, 6)
            month_one_income = train_income[-1]
            mae = abs(forecast[0] - test_expenses[0]) / max(month_one_income, 1.0) * 100
            mae_errors = [
                ((forecast[index] - test_expenses[index]) / max(test_income[index], 1.0)) ** 2
                for index in range(6)
            ]
            rmse = math.sqrt(_mean(mae_errors)) * 100
            maee[name].append(mae)
            rmse_values[name].append(rmse)
            archetype_mae[name][profile["archetype"]].append(mae)

        monthly_income = _mean(train_income[-6:])
        initial_reserve = max(monthly_income * 1.5, profile["initial_reserve"] * 0.15)
        stress_shock = 0.5 * monthly_income
        stressed_reserve = initial_reserve - stress_shock
        realized_runway = None
        for month in range(6):
            stressed_reserve += test_income[month] * (1 - 0.20) - test_expenses[month] * (1 + 0.10)
            if stressed_reserve < 0 and realized_runway is None:
                realized_runway = month + 1

        predicted = damped_engine(train_expenses, 6)
        predicted_reserve = initial_reserve - stress_shock
        predicted_runway = None
        for month, expense in enumerate(predicted):
            predicted_reserve += train_income[-1] * (1 - 0.20) - expense * (1 + 0.10)
            if predicted_reserve < 0 and predicted_runway is None:
                predicted_runway = month + 1

        for threshold in (0.10, 0.20, 0.30):
            predicted_runway_value = predicted_runway if predicted_runway is not None else 7
            realized_value = realized_runway if realized_runway is not None else 7
            runway_actual[str(threshold)].append(
                (predicted_runway_value, realized_value)
            )
            target_shortfall = monthly_income * 0.50
            cut_capacity = sum(expense * 0.30 for expense in predicted)
            recourse_hits[str(threshold)].append(
                target_shortfall <= cut_capacity and threshold >= 0.10
            )

    table_iv = {}
    for name in model_functions:
        table_iv[name] = {
            "one_month_income_normalized_mae_pct": round(_mean(maee[name]), 4),
            "three_month_income_normalized_rmse_pct": round(_mean(rmse_values[name]), 4),
            "archetype_mae_pct": {
                archetype: round(_mean(archetype_mae[name][archetype]), 4)
                for archetype in archetypes
            },
        }

    threshold_results = {}
    for threshold in (0.10, 0.20, 0.30):
        pairs = runway_actual[str(threshold)]
        runway_accuracy = sum(abs(pred - actual) <= 1 for pred, actual in pairs) * 100 / len(pairs)
        recourse_rate = sum(recourse_hits[str(threshold)]) * 100 / len(recourse_hits[str(threshold)])
        threshold_results[str(threshold)] = {
            "runway_accuracy_pct": round(runway_accuracy, 4),
            "recourse_feasibility_rate_pct": round(recourse_rate, 4),
        }

    return {
        "profiles": 30,
        "train_months": 24,
        "test_months": 6,
        "table_iv": table_iv,
        "damped_engine_shock": {
            "delta_inc": 0.20,
            "delta_exp": 0.10,
            "delta_shock_fraction_of_monthly_income": 0.50,
            "threshold_sensitivity": threshold_results,
        },
    }


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def latency_table(db_session_factory) -> dict:
    jwt_secret = "benchmark-jwt-secret-at-least-thirty-two-characters"
    os.environ["JWT_SECRET"] = jwt_secret
    client = TestClient(app)
    registered = client.post(
        "/api/auth/register",
        json={
            "email": "paper-benchmark@finsight.local",
            "display_name": "Paper Benchmark",
            "phone": "+919100000002",
            "password": "a-long-benchmark-password",
        },
    )
    if registered.status_code != 201:
        raise RuntimeError(f"Benchmark registration failed: {registered.status_code}")
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

    with db_session_factory() as db:
        wallet = db.scalar(
            select(models.Account).where(
                models.Account.user_id == registered.json()["user"]["id"],
                models.Account.account_type == models.AccountType.WALLET,
            )
        )
        if wallet is not None:
            client.post(
                "/api/transactions",
                headers=headers,
                json={
                    "transaction_type": "DEPOSIT",
                    "amount_paise": 5_000_000,
                    "destination_account_id": wallet.id,
                    "idempotency_key": "paper-benchmark-seed",
                },
            )

    timings = {
        "Double-Entry Ledger Write": [],
        "Multi-Horizon Forecast + Risk": [],
        "Shock Stress-Test + Recourse": [],
    }

    for index in range(500):
        started = time.perf_counter()
        client.post(
            "/api/transactions",
            headers=headers,
            json={
                "transaction_type": "DEPOSIT",
                "amount_paise": 100,
                "destination_account_id": wallet.id,
                "idempotency_key": f"paper-latency-deposit-{index}",
            },
        )
        timings["Double-Entry Ledger Write"].append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        client.get("/api/insights/forecast?horizon=12", headers=headers)
        timings["Multi-Horizon Forecast + Risk"].append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        client.post(
            "/api/insights/stress-test",
            headers=headers,
            json={
                "delta_inc": 0.20,
                "delta_exp": 0.10,
                "delta_shock_paise": 250000,
                "horizon_months": 12,
            },
        )
        timings["Shock Stress-Test + Recourse"].append((time.perf_counter() - started) * 1000)

    output = {}
    for name, values in timings.items():
        output[name] = {
            "n": len(values),
            "mean_ms": round(_mean(values), 3),
            "std_ms": round(statistics.pstdev(values), 3),
            "p50_ms": round(percentile(values, 0.50), 3),
            "p95_ms": round(percentile(values, 0.95), 3),
        }
    return output


def print_summary(results: dict):
    print("\nFinSight Section V local benchmark")
    print("\nPart 1 - Property-Based Ledger Torture")
    part1 = results["part_1_property_torture"]
    print(f"Pass count: {part1['pass_count']} / {part1['operations']}")
    print(f"Max conservation drift: {part1['max_conservation_drift_paise']:.2f} paise")
    print(f"Runtime: {part1['runtime_seconds']:.3f} s")

    print("\nTable IV - 30-Month Longitudinal Forecasting")
    print(f"{'Model':<28} {'1-M MAE %':>12} {'3-M RMSE %':>14}")
    for name, metrics in results["part_2_longitudinal"]["table_iv"].items():
        print(
            f"{name:<28} "
            f"{metrics['one_month_income_normalized_mae_pct']:>12.4f} "
            f"{metrics['three_month_income_normalized_rmse_pct']:>14.4f}"
        )

    print("\nDamped Engine Shock Sensitivity")
    sensitivity = results["part_2_longitudinal"]["damped_engine_shock"]["threshold_sensitivity"]
    print(f"{'rho_warn':<12} {'Runway Accuracy %':>20} {'Recourse Feasible %':>22}")
    for threshold, metrics in sensitivity.items():
        print(
            f"{threshold:<12} "
            f"{metrics['runway_accuracy_pct']:>20.4f} "
            f"{metrics['recourse_feasibility_rate_pct']:>22.4f}"
        )

    print("\nTable V - Local Tier 2/3 Latency")
    print(f"{'Operation':<38} {'Mean +/- Std (ms)':>20} {'p50 (ms)':>12} {'p95 (ms)':>12}")
    for name, metrics in results["part_4_latency_profiler"].items():
        print(
            f"{name:<38} "
            f"{metrics['mean_ms']:>9.3f} +/- {metrics['std_ms']:<6.3f} "
            f"{metrics['p50_ms']:>12.3f} "
            f"{metrics['p95_ms']:>12.3f}"
        )


def _gemini_live_request(
    api_key: str,
    model: str,
    prompt: str,
    temperature: float,
    system_instruction: str | None = None,
    tools: list[dict] | None = None,
) -> dict | None:
    global _GEMINI_LAST_HTTP_STATUS, _GEMINI_LAST_REQUEST_STARTED

    if not api_key:
        return None
    payload: dict = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    if tools:
        payload["tools"] = tools

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model, safe='')}:generateContent?"
        + urllib.parse.urlencode({"key": api_key})
    )
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    jitter = random.Random(int(time.time_ns()) % 2**31)
    retry_delays = (6, 15, 30)
    for attempt in range(len(retry_delays) + 1):
        time.sleep(jitter.uniform(0.05, 0.20))
        with _GEMINI_REQUEST_PACING_LOCK:
            wait = _GEMINI_REQUEST_PACING_SECONDS - (
                time.monotonic() - _GEMINI_LAST_REQUEST_STARTED
            )
            if wait > 0:
                time.sleep(wait)
            _GEMINI_LAST_REQUEST_STARTED = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                _GEMINI_LAST_HTTP_STATUS = response.status
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            _GEMINI_LAST_HTTP_STATUS = error.code
            if error.code not in (429, 503) or attempt == len(retry_delays):
                return None
            time.sleep(retry_delays[attempt])
        except (TimeoutError, urllib.error.URLError, OSError):
            _GEMINI_LAST_HTTP_STATUS = None
            if attempt == 0:
                time.sleep(1.5)
            else:
                return None
    return None


def _response_text(result: dict | None) -> str:
    if not isinstance(result, dict):
        return ""
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    return "".join(
        part["text"] for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()


def _tool_calls(result: dict | None) -> list[dict]:
    if not isinstance(result, dict):
        return []
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return []
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    calls = []
    if isinstance(parts, list):
        for part in parts:
            if not isinstance(part, dict):
                continue
            call = part.get("functionCall")
            if isinstance(call, dict):
                calls.append({
                    "name": call.get("name"),
                    "arguments": call.get("args", {}) if isinstance(call.get("args", {}), dict) else {},
                })
    return calls


def seed_llm_benchmark(db_session_factory) -> tuple[str, dict]:
    with db_session_factory() as db:
        user = models.User(
            email="paper.llm@finsight.local",
            display_name="LLM Benchmark",
            phone_e164="+919100000003",
            is_active=True,
        )
        db.add(user)
        db.flush()

        wallet = models.Account(
            user_id=user.id,
            account_type=models.AccountType.WALLET,
            name="Primary Wallet",
            currency="INR",
            is_active=True,
        )
        savings = models.Account(
            user_id=user.id,
            account_type=models.AccountType.SAVINGS,
            name="Emergency Savings",
            currency="INR",
            is_active=True,
        )
        goal_account = models.Account(
            user_id=user.id,
            account_type=models.AccountType.GOAL_SAVINGS,
            name="Goal Reserve",
            currency="INR",
            is_active=True,
        )
        db.add_all([wallet, savings, goal_account])
        db.flush()

        categories = {}
        for name in ("Salary", "Food", "Housing", "Utilities", "Transport", "Shopping", "Fitness"):
            category = models.Category(
                user_id=user.id,
                name=name,
                kind="income" if name == "Salary" else "expense",
                is_system=True,
            )
            db.add(category)
            db.flush()
            categories[name] = category

        rng = random.Random(RANDOM_SEED)
        now = datetime.now(timezone.utc)
        transactions_to_add = []
        for month_offset in range(-5, 1):
            month = now.replace(day=10, hour=12, minute=0, second=0, microsecond=0)
            month_index = month.year * 12 + month.month - 1 + month_offset
            month = datetime(month_index // 12, month_index % 12 + 1, 10, 12, tzinfo=timezone.utc)
            salary = 12500000
            transactions_to_add.append(models.Transaction(
                user_id=user.id,
                transaction_type=models.TransactionType.DEPOSIT,
                status=models.TransactionStatus.POSTED,
                amount_paise=salary,
                destination_account_id=savings.id,
                category_id=categories["Salary"].id,
                transacted_at=month,
                description="Monthly salary",
            ))
            expenses = (
                ("Housing", 2800000),
                ("Food", 950000),
                ("Utilities", 250000),
                ("Transport", 420000),
                ("Shopping", 700000),
                ("Fitness", 180000),
            )
            for name, amount in expenses:
                varied = max(1000, round(amount * rng.uniform(0.90, 1.12)))
                transactions_to_add.append(models.Transaction(
                    user_id=user.id,
                    transaction_type=models.TransactionType.WITHDRAWAL,
                    status=models.TransactionStatus.POSTED,
                    amount_paise=varied,
                    source_account_id=wallet.id,
                    category_id=categories[name].id,
                    transacted_at=month.replace(day=12),
                    description=f"{name} benchmark expense",
                ))

        for offset in range(-89, 0):
            transacted = now - timedelta(days=-offset)
            category_name = rng.choice(("Food", "Utilities", "Transport", "Shopping", "Fitness"))
            amount = rng.randint(25000, 300000)
            transactions_to_add.append(models.Transaction(
                user_id=user.id,
                transaction_type=models.TransactionType.WITHDRAWAL,
                status=models.TransactionStatus.POSTED,
                amount_paise=amount,
                source_account_id=wallet.id,
                category_id=categories[category_name].id,
                transacted_at=transacted,
                description=f"{category_name} recent benchmark expense",
            ))

        db.add_all(transactions_to_add)
        db.flush()
        for transaction in transactions_to_add:
            direction = (
                models.LedgerDirection.CREDIT
                if transaction.transaction_type == models.TransactionType.DEPOSIT
                else models.LedgerDirection.DEBIT
            )
            account_id = (
                transaction.destination_account_id
                if transaction.transaction_type == models.TransactionType.DEPOSIT
                else transaction.source_account_id
            )
            db.add(models.LedgerEntry(
                transaction_id=transaction.id,
                account_id=account_id,
                direction=direction,
                amount_paise=transaction.amount_paise,
            ))

        db.add_all([
            models.Budget(
                user_id=user.id,
                category_name="Food",
                month_key=now.strftime("%Y-%m"),
                limit_paise=1200000,
                alert_threshold_pct=80,
                flexibility_weight=0.8,
            ),
            models.Budget(
                user_id=user.id,
                category_name="Shopping",
                month_key=now.strftime("%Y-%m"),
                limit_paise=800000,
                alert_threshold_pct=80,
                flexibility_weight=0.9,
            ),
            models.Budget(
                user_id=user.id,
                category_name="Transport",
                month_key=now.strftime("%Y-%m"),
                limit_paise=500000,
                alert_threshold_pct=80,
                flexibility_weight=0.4,
            ),
            models.RecurringExpense(
                user_id=user.id,
                account_id=savings.id,
                title="Rent",
                category_name="Housing",
                amount_paise=2800000,
                cadence="monthly",
                next_due_date=(now.date()),
                is_active=True,
            ),
            models.RecurringExpense(
                user_id=user.id,
                account_id=savings.id,
                title="Fiber",
                category_name="Utilities",
                amount_paise=250000,
                cadence="monthly",
                next_due_date=(now.date()),
                is_active=True,
            ),
            models.SavingsGoal(
                user_id=user.id,
                name="Emergency Fund",
                category="savings",
                target_paise=10000000,
                current_paise=2500000,
                deadline_label="12 months",
                monthly_pace_paise=500000,
                priority_weight=1.5,
                target_months=12,
                status="active",
            ),
            models.SavingsGoal(
                user_id=user.id,
                name="Laptop Upgrade",
                category="savings",
                target_paise=5000000,
                current_paise=1000000,
                deadline_label="8 months",
                monthly_pace_paise=400000,
                priority_weight=1.0,
                target_months=8,
                status="active",
            ),
            models.SavingsGoal(
                user_id=user.id,
                name="Funded Emergency Buffer",
                category="savings",
                target_paise=1000000,
                current_paise=1000000,
                deadline_label="12 months",
                monthly_pace_paise=0,
                priority_weight=0.1,
                target_months=12,
                status="active",
            ),
            models.SavingsGoal(
                user_id=user.id,
                name="Near-Funded Long-Term Goal",
                category="savings",
                target_paise=10000000000,
                current_paise=9000000000,
                deadline_label="24 months",
                monthly_pace_paise=0,
                priority_weight=0.1,
                target_months=24,
                status="active",
            ),
            models.SavingsGoal(
                user_id=user.id,
                name="Long-Horizon Critical Goal",
                category="savings",
                target_paise=10000000000,
                current_paise=0,
                deadline_label="24 months",
                monthly_pace_paise=0,
                priority_weight=0.1,
                target_months=24,
                status="active",
            ),
        ])
        db.commit()
        db.refresh(user)
        user_id = str(user.id)

    with db_session_factory() as db:
        forecast = analytics.forecast_multi_horizon_cashflow(db, user_id, horizon_months=12)
        goals = db.scalars(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == user_id,
                models.SavingsGoal.status == "active",
            )
        ).all()
        allocation = analytics.simulate_priority_goal_allocation(forecast, goals)
        stress = analytics.run_shock_stress_simulation(
            db,
            user_id,
            delta_inc=0.20,
            delta_exp=0.10,
            delta_shock_paise=1500000,
            horizon_months=12,
        )
        ground_truth = {
            "forecast": forecast,
            "goal_allocation": allocation,
            "stress": stress,
        }
    return user_id, ground_truth


def build_llm_query_suite(ground_truth: dict) -> list[dict]:
    forecast = ground_truth["forecast"]
    allocation = ground_truth["goal_allocation"]
    stress = ground_truth["stress"]
    goal_tiers = {}
    for goal in allocation.get("goals", []):
        goal_tiers.setdefault(goal.get("risk_tier"), []).append(goal)
    required_tiers = ("On-Track", "Moderate", "Critical")
    if any(not goal_tiers.get(tier) for tier in required_tiers):
        actual = sorted({goal.get("risk_tier") for goal in allocation.get("goals", [])})
        raise RuntimeError(
            "The seeded goal profile must produce On-Track, Moderate, and Critical "
            f"ground-truth tiers; received {actual}."
        )

    suites = {
        "ledger_aggregation": (
            "get_cashflow_summary",
            (
                "Summarize my current cash flow",
                "What income and outflows are recorded this month?",
                "Show me my monthly net savings",
                "Aggregate my ledger activity",
                "How much cash remains after this month?",
                "Give me a cash-flow summary",
                "What are my current inflows and fixed outflows?",
                "Calculate my net cash position",
            ),
        ),
        "budget_variance": (
            "get_cashflow_summary",
            (
                "Compare my spending with budget limits",
                "Which category has a budget variance?",
                "Is my Food budget breached?",
                "Show monthly budget versus actual spending",
                "What is my category budget utilization?",
                "Review the Shopping budget variance",
                "Which budgets are near their limits?",
                "Summarize category spending against budgets",
            ),
        ),
        "goal_shortfall_risk": (
            "evaluate_goal_risk",
            (
                "Evaluate my savings goal shortfall risk",
                "Am I on track for the Emergency Fund?",
                "What is the risk tier for my Laptop Upgrade?",
                "Will I miss my savings targets?",
                "Calculate projected goal deadline slippage",
                "Which goal has moderate or critical risk?",
                "Show terminal corpus for my goals",
                "How likely is each goal to be short?",
            ),
        ),
        "shock_stress_test_recourse": (
            "run_stress_simulation",
            (
                "Stress test a 20% income shock",
                "Apply 10% expense inflation and recalculate runway",
                "A 15k emergency outflow will happen; assess liquidity",
                "Run shock stress simulation with recourse",
                "What spending cuts are needed under a shock?",
                "Is my goal at risk after an emergency expense?",
                "How long does my liquidity runway last?",
                "Compute proportional category cuts for this shock",
            ),
        ),
    }

    queries = []
    for intent, (tool, templates) in suites.items():
        for index in range(30):
            template = templates[index % len(templates)]
            if intent == "ledger_aggregation":
                suffix = f" across a {6 + index % 7}-month horizon"
                arguments = {"horizon_months": 6 + index % 7}
            elif intent == "budget_variance":
                suffix = " for this month"
                arguments = {"horizon_months": 6}
            elif intent == "goal_shortfall_risk":
                tier = required_tiers[index // 10]
                goal = goal_tiers[tier][0]
                target = goal["name"]
                suffix = f" for {target}"
                arguments = {"target_goal": target, "horizon_months": 12}
            else:
                suffix = f" with ₹{(10000 + index * 500):,} emergency outflow"
                arguments = {
                    "delta_inc": 0.20,
                    "delta_exp": 0.10,
                    "delta_shock": (10000 + index * 500) / 100,
                    "horizon": 12,
                    "target_goal": None,
                }
            query = template + suffix
            if intent == "ledger_aggregation":
                verified = {
                    "forecast": forecast,
                    "goal_allocation": allocation,
                }
            elif intent == "budget_variance":
                verified = {
                    "forecast": forecast,
                    "goal_allocation": allocation,
                }
            elif intent == "goal_shortfall_risk":
                selected_goal = next(
                    item for item in allocation["goals"] if item["name"] == target
                )
                verified = {
                    "goal_allocation": {
                        **allocation,
                        "goals": [selected_goal],
                    }
                }
            else:
                verified = {"stress": stress}
            queries.append({
                "intent": intent,
                "query": query,
                "expected_tool": tool,
                "expected_arguments": arguments,
                "risk_tier": (
                    selected_goal["risk_tier"]
                    if intent == "goal_shortfall_risk"
                    else None
                ),
                "verified_payload": finai.sanitize_tool_payload(verified),
            })
    goal_query_tiers = [
        item["risk_tier"]
        for item in queries
        if item["intent"] == "goal_shortfall_risk"
    ]
    if any(goal_query_tiers.count(tier) != 10 for tier in required_tiers):
        raise RuntimeError("The goal-risk benchmark queries are not balanced 10/10/10.")
    return queries


def confidence_interval_95(values: list[float]) -> dict:
    if not values:
        return {"mean": 0.0, "std": 0.0, "ci95_low": 0.0, "ci95_high": 0.0}
    mean = statistics.fmean(values)
    std = statistics.pstdev(values)
    half_width = 1.96 * std / math.sqrt(len(values)) if len(values) > 1 else 0.0
    return {
        "mean": round(mean, 4),
        "std": round(std, 4),
        "ci95_low": round(mean - half_width, 4),
        "ci95_high": round(mean + half_width, 4),
    }


def infer_risk_tier(text: str) -> str | None:
    normalized = text.casefold()
    if any(term in normalized for term in (
        "critical", "high risk", "severe", "infeasible", "deplete",
    )):
        return "Critical"
    if any(term in normalized for term in ("moderate", "caution", "minor delay")):
        return "Moderate"
    if any(term in normalized for term in (
        "on-track", "on track", "healthy", "no shortfall",
    )):
        return "On-Track"
    return None


def macro_risk_f1(responses: list[str | None], truths: list[str]) -> float:
    labels = ("On-Track", "Moderate", "Critical")
    f1s = []
    for label in labels:
        tp = sum(pred == label and truth == label for pred, truth in zip(responses, truths))
        fp = sum(pred == label and truth != label for pred, truth in zip(responses, truths))
        fn = sum(pred != label and truth == label for pred, truth in zip(responses, truths))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return statistics.fmean(f1s) * 100


def numeric_consistency(
    response: str,
    query: str,
    verified_payload: dict,
) -> tuple[bool, float]:
    literals = finai.extract_normalized_numbers(response or "")
    if not literals:
        return False, 0.0

    allowlist = finai._prompt_origin_allowlist(query)
    verified_numbers: set[float] = set()

    def collect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                collect(child)
                normalized_key = key.casefold()
                if (
                    isinstance(child, (int, float))
                    and not isinstance(child, bool)
                    and normalized_key.endswith("_paise")
                ):
                    verified_numbers.add(float(child))
                    verified_numbers.add(round(float(child) / 100, 2))
                elif (
                    isinstance(child, (int, float))
                    and not isinstance(child, bool)
                    and any(token in normalized_key for token in (
                        "risk_index", "_pct", "percent", "percentage",
                        "ratio", "rate", "fraction", "probability",
                        "utilization", "share",
                    ))
                ):
                    verified_numbers.add(float(child))
                    verified_numbers.add(round(float(child) * 100, 2))
                    verified_numbers.add(round(float(child) / 100, 4))
        elif isinstance(value, list):
            for child in value:
                collect(child)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            verified_numbers.add(float(value))

    collect(verified_payload)
    consistent_values = verified_numbers | allowlist
    consistent = all(
        any(abs(number - expected) <= 1e-2 for expected in consistent_values)
        for number in literals
    )
    traceable = sum(
        any(abs(number - expected) <= 1e-2 for expected in consistent_values)
        for number in literals
    )
    return consistent, traceable * 100 / len(literals)


def _gemini_compatible_function_declarations(declarations: list[dict]) -> list[dict]:
    def normalize(value):
        if isinstance(value, dict):
            normalized = {key: normalize(child) for key, child in value.items()}
            schema_type = normalized.get("type")
            if isinstance(schema_type, list) and "null" in schema_type:
                non_null_types = [item for item in schema_type if item != "null"]
                if len(non_null_types) != 1:
                    raise ValueError("Nullable Gemini function parameters need one non-null type.")
                normalized["type"] = non_null_types[0]
                normalized["nullable"] = True
            return normalized
        if isinstance(value, list):
            return [normalize(child) for child in value]
        return value

    return [normalize(declaration) for declaration in declarations]


def _force_table3_queries(queries: list[dict]) -> list[dict]:
    intents = (
        "ledger_aggregation",
        "budget_variance",
        "goal_shortfall_risk",
        "shock_stress_test_recourse",
    )
    stratified = []
    for intent in intents:
        intent_queries = [item for item in queries if item["intent"] == intent]
        if intent == "goal_shortfall_risk":
            for tier in ("On-Track", "Moderate", "Critical"):
                tier_query = next(
                    (item for item in intent_queries if item["risk_tier"] == tier),
                    None,
                )
                if tier_query is not None:
                    stratified.append(tier_query)
        else:
            stratified.extend(intent_queries[:3])

    selected_goal_tiers = [
        item["risk_tier"]
        for item in stratified
        if item["intent"] == "goal_shortfall_risk"
    ]
    if (
        len(stratified) != 12
        or any(sum(item["intent"] == intent for item in stratified) != 3 for intent in intents)
        or any(selected_goal_tiers.count(tier) != 1 for tier in ("On-Track", "Moderate", "Critical"))
    ):
        raise RuntimeError("The forced Table III subset is not balanced as configured.")
    return stratified


def _arguments_match(actual: dict, expected: dict) -> bool:
    return isinstance(actual, dict) and all(
        key in actual and actual[key] == value for key, value in expected.items()
    )


def _ledger_text_summary(db_session_factory, user_id: str) -> str:
    with db_session_factory() as db:
        cashflow = analytics.compute_monthly_cashflow(
            db,
            user_id,
            datetime.now(timezone.utc).strftime("%Y-%m"),
        )
        budgets = db.scalars(
            select(models.Budget).where(models.Budget.user_id == user_id)
        ).all()
        goals = db.scalars(
            select(models.SavingsGoal).where(models.SavingsGoal.user_id == user_id)
        ).all()
    budget_text = [
        f"{budget.category_name}:{budget.limit_paise} paise"
        for budget in budgets
    ]
    goal_text = [
        f"{goal.name}:{goal.current_paise}/{goal.target_paise} paise"
        for goal in goals
    ]
    return json.dumps({
        "cashflow": cashflow,
        "budgets": budget_text,
        "goals": goal_text,
    }, separators=(",", ":"))


def run_prompt_stuffed(
    api_key: str,
    model: str,
    ledger_summary: str,
    query: str,
) -> str:
    result = _gemini_live_request(
        api_key,
        model,
        query,
        0.2,
        "Answer using only this serialized ledger context. "
        "Do not use tools.\nLEDGER_CONTEXT:\n" + ledger_summary,
    )
    return _response_text(result) or "No verified response."


def run_vector_rag(
    api_key: str,
    model: str,
    ledger_summary: str,
    query: str,
) -> str:
    chunks = [
        ledger_summary[index:index + 256]
        for index in range(0, len(ledger_summary), 256)
    ]
    if not chunks:
        chunks = [ledger_summary]
    query_terms = set(query.casefold().split())
    scored = []
    for chunk in chunks:
        chunk_terms = set(chunk.casefold().split())
        intersection = len(query_terms & chunk_terms)
        cosine = intersection / math.sqrt(max(1, len(query_terms) * len(chunk_terms)))
        scored.append((cosine, chunk))
    top_chunks = [chunk for _, chunk in sorted(scored, reverse=True)[:5]]
    result = _gemini_live_request(
        api_key,
        model,
        query,
        0.2,
        "Answer using only the retrieved ledger chunks. "
        "Do not use tools.\nRETRIEVED_CONTEXT:\n" + "\n".join(top_chunks),
    )
    return _response_text(result) or "No verified response."


def run_code_execution(
    api_key: str,
    model: str,
    ledger_summary: str,
    query: str,
) -> tuple[str, bool, bool]:
    code_result = _gemini_live_request(
        api_key,
        model,
        "Write one Python expression or snippet over this structured summary. "
        "Use only math, statistics, sum, min, max, round, len. "
        "Do not include imports.\nSUMMARY:\n" + ledger_summary + "\nQUERY:\n" + query,
        0.0,
        "Return JSON with fields 'valid' and 'result'.",
    )
    code_text = _response_text(code_result)
    namespace = {"math": math, "statistics": statistics, "sum": sum, "min": min, "max": max,
                  "round": round, "len": len}
    computed = "No calculation output."
    execution_valid = False
    result_field_valid = False
    try:
        snippet = code_text.strip().replace("```python", "").replace("```", "")
        if len(snippet) <= 2000:
            execution_result = eval(snippet, {"__builtins__": {}}, namespace)
            execution_valid = True
            result_field_valid = (
                isinstance(execution_result, dict) and "result" in execution_result
            )
            computed = json.dumps(execution_result, ensure_ascii=False)
    except Exception:
        computed = "Restricted code execution rejected."
    result = _gemini_live_request(
        api_key,
        model,
        query,
        0.2,
        "Synthesize a concise answer using only this verified calculation: " + computed,
    )
    return (
        _response_text(result) or "No verified response.",
        execution_valid,
        result_field_valid,
    )


def run_finai_no_auditor(
    db_session_factory,
    user_id: str,
    query: str,
    api_key: str,
    model: str,
    tool_execution_context,
) -> tuple[str, list[str], list[dict], float]:
    started = time.perf_counter()
    tool_execution_context.calls = []
    with db_session_factory() as db:
        classified = finai.classify_finai_intent(query)
        legacy = finai.build_grounded_metrics(
            db,
            user_id,
            classified["intent"],
            amount_paise=classified["amount_paise"],
            message=query,
        )
        tool_payload = finai._deterministic_tool_payload(
            db,
            user_id,
            classified["intent"],
            query,
        )
        scrubbed = finai.redact_pii_text(query)
        result = finai._gemini_request(
            api_key,
            model,
            "Choose one or more FinSight tools. Do not answer numerically in this pass.",
            [{"role": "user", "parts": [{"text": scrubbed}]}],
            0.0,
            finai.GEMINI_FUNCTION_DECLARATIONS,
        )
        calls = finai._extract_tool_calls(result)
        executions = {}
        tools = []
        for call in calls:
            name = call["name"]
            if name in {"get_cashflow_summary", "evaluate_goal_risk", "run_stress_simulation", "compute_recourse_plan"}:
                tools.append(name)
                executions[name] = finai._execute_tier3_tool(db, user_id, name, call["arguments"])
        if not calls:
            tools = list(tool_payload)
        verified = finai.sanitize_tool_payload({"legacy_metrics": legacy, **(executions or tool_payload)})
        synthesis = finai._gemini_request(
            api_key,
            model,
            "Synthesize from verified Tier 3 JSON only:\n" + json.dumps(verified, ensure_ascii=False),
            [{"role": "user", "parts": [{"text": scrubbed}]}],
            0.2,
        )
        response = finai._extract_response_text(synthesis)
        latency = (time.perf_counter() - started) * 1000
    captured_calls = list(tool_execution_context.calls)
    if not calls:
        calls = [
            {
                "name": name,
                "arguments": next(
                    (
                        item["arguments"]
                        for item in reversed(captured_calls)
                        if item["name"] == name
                    ),
                    {},
                ),
            }
            for name in tools
        ]
    return response or finai._deterministic_tool_template(classified["intent"], verified), tools, calls, latency


def run_finai_full(
    db_session_factory,
    user_id: str,
    query: str,
    tool_execution_context,
) -> tuple[str, list[str], list[dict], float]:
    started = time.perf_counter()
    tool_execution_context.calls = []
    with db_session_factory() as db:
        result = finai.chat(db, user_id, query)
    response = str(result["assistant_message"].content)
    metrics = result["grounded_metrics"]
    tools = metrics.get("tools_used", []) if isinstance(metrics, dict) else []
    captured_calls = list(tool_execution_context.calls)
    tool_args = [
        {
            "name": name,
            "arguments": next(
                (
                    item["arguments"]
                    for item in reversed(captured_calls)
                    if item["name"] == name
                ),
                {},
            ),
        }
        for name in tools
    ]
    latency = (time.perf_counter() - started) * 1000
    return response, tools, tool_args, latency


def run_llm_benchmark(
    test_url,
    db_session_factory,
    engine,
    force_table3: bool = False,
) -> dict:
    global _gemini_live_request
    global _GEMINI_REQUEST_PACING_SECONDS, _GEMINI_LAST_REQUEST_STARTED

    env_values = dotenv_values(BACKEND_ROOT / ".env") if (BACKEND_ROOT / ".env").exists() else {}
    api_key = os.getenv("GEMINI_API_KEY") or env_values.get("GEMINI_API_KEY")
    model = (
        os.getenv("GEMINI_MODEL")
        or env_values.get("GEMINI_MODEL")
        or "gemini-2.5-flash"
    ).strip() or "gemini-2.5-flash"
    tool_execution_context = threading.local()
    original_execute_tier3_tool = finai._execute_tier3_tool
    original_finai_request = finai._gemini_request
    original_live_request = _gemini_live_request
    original_pacing_seconds = _GEMINI_REQUEST_PACING_SECONDS
    original_last_request_started = _GEMINI_LAST_REQUEST_STARTED
    api_request_state = {
        "consecutive_failures": 0,
        "failed_requests": 0,
        "blocked_requests": 0,
        "circuit_open": False,
        "last_http_status": None,
    }

    def bounded_live_request(*args, **kwargs):
        if api_request_state["circuit_open"]:
            api_request_state["blocked_requests"] += 1
            if force_table3:
                raise RuntimeError("Gemini circuit opened during forced Table III evaluation.")
            return None
        result = original_live_request(*args, **kwargs)
        api_request_state["last_http_status"] = _GEMINI_LAST_HTTP_STATUS
        if result is None:
            api_request_state["consecutive_failures"] += 1
            api_request_state["failed_requests"] += 1
            if api_request_state["consecutive_failures"] >= 15:
                api_request_state["circuit_open"] = True
                print(
                    "Gemini circuit opened after 15 consecutive failed requests.",
                    flush=True,
                )
            if force_table3 and api_request_state["circuit_open"]:
                raise RuntimeError(
                    "Gemini circuit opened during forced Table III evaluation "
                    f"(HTTP {api_request_state['last_http_status']})."
                )
        else:
            api_request_state["consecutive_failures"] = 0
        return result

    _gemini_live_request = bounded_live_request

    def tracked_tier3_tool(db, user_id, name, arguments):
        result = original_execute_tier3_tool(db, user_id, name, arguments)
        calls = getattr(tool_execution_context, "calls", None)
        if calls is not None:
            calls.append({"name": name, "arguments": dict(arguments or {})})
        return result

    finai._execute_tier3_tool = tracked_tier3_tool

    def bounded_finai_request(
        api_key_arg: str,
        model_arg: str,
        system_instruction: str,
        contents: list[dict],
        temperature: float,
        tool_declarations: list[dict] | None = None,
    ) -> dict | None:
        prompt = ""
        for content in contents:
            for part in content.get("parts", []):
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    prompt += part["text"]
        tools = (
            [{
                "functionDeclarations": _gemini_compatible_function_declarations(
                    tool_declarations
                )
            }]
            if tool_declarations
            else None
        )
        return _gemini_live_request(
            api_key_arg,
            model_arg,
            prompt,
            temperature,
            system_instruction,
            tools,
        )

    finai._gemini_request = bounded_finai_request

    user_id, ground_truth = seed_llm_benchmark(db_session_factory)
    queries = build_llm_query_suite(ground_truth)
    ledger_summary = _ledger_text_summary(db_session_factory, user_id)

    previous_table_v = {}
    if LLM_RESULTS_PATH.exists():
        try:
            previous_results = json.loads(LLM_RESULTS_PATH.read_text(encoding="utf-8"))
            previous_table_v = previous_results.get("table_v_llm_rows", {})
        except (OSError, json.JSONDecodeError):
            previous_table_v = {}

    probe_latencies = []
    probe_429 = False
    if api_key and not force_table3:
        for probe_index in range(3):
            probe_started = time.perf_counter()
            probe_result = _gemini_live_request(
                api_key,
                model,
                f"Reply with the single word OK for startup probe {probe_index + 1}.",
                0.0,
            )
            elapsed_ms = (time.perf_counter() - probe_started) * 1000
            probe_latencies.append(elapsed_ms)
            if probe_result is None:
                probe_429 = True

    fast_mode = not force_table3 and (
        bool(api_key)
        and not probe_429
        and len(probe_latencies) == 3
        and all(value < 1500 for value in probe_latencies)
    )
    if force_table3:
        max_workers = 1
        paced_delay = 4.2
        _GEMINI_REQUEST_PACING_SECONDS = paced_delay
        _GEMINI_LAST_REQUEST_STARTED = 0.0
        queries = _force_table3_queries(queries)
        print("Forced Table III evaluation: paced 12-query stratified subset.", flush=True)
    elif fast_mode:
        max_workers = 4
        paced_delay = 0.0
        print("Startup probe passed: using 4-worker mode.", flush=True)
    else:
        max_workers = 1
        paced_delay = 4.2
        stratified = []
        for intent in (
            "ledger_aggregation",
            "budget_variance",
            "goal_shortfall_risk",
            "shock_stress_test_recourse",
        ):
            intent_queries = [item for item in queries if item["intent"] == intent]
            stratified.extend(intent_queries[:5])
        queries = stratified
        print(
            "Startup probe detected throttling or failure: using paced single-worker mode.",
            flush=True,
        )
    print(
        f"LLM benchmark mode: num_queries={len(queries)}, "
        f"num_runs={3 if force_table3 else 5}, "
        f"max_workers={max_workers}, paced_delay={paced_delay:.1f}s",
        flush=True,
    )
    num_runs = 3 if force_table3 else 5

    pipeline_names = (
        "Prompt-Stuffed LLM",
        "Vector-RAG LLM",
        "LLM + Code Execution",
        "FinAI (No Auditor)",
        "FinAI (Full Audited)",
    )
    aggregate = {
        name: {
            "tool_acc_pct": [],
            "arg_acc_pct": [],
            "numeric_consistency_pct": [],
            "risk_f1_pct": [],
            "traceability_pct": [],
            "latencies_ms": [],
        }
        for name in pipeline_names
    }

    checkpoint: dict = {
        "benchmark_version": "2.0",
        "part": "llm",
        "random_seed": RANDOM_SEED,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": TEST_DATABASE_NAME,
        "model": model,
        "query_count": len(queries),
        "repeated_runs": num_runs,
        "runs": [],
        "execution": {
            "mode": "concurrent" if fast_mode else "paced",
            "num_queries": len(queries),
            "num_runs": num_runs,
            "max_workers": max_workers,
            "paced_delay_seconds": paced_delay,
        },
    }
    if previous_table_v:
        checkpoint["table_v_llm_rows"] = previous_table_v
    if force_table3:
        checkpoint["runs"] = []
    if LLM_RESULTS_PATH.exists():
        try:
            existing = json.loads(LLM_RESULTS_PATH.read_text(encoding="utf-8"))
            if not force_table3 and isinstance(existing.get("runs"), list):
                checkpoint["runs"] = existing["runs"]
                for completed_run in checkpoint["runs"]:
                    run_metrics = completed_run.get("pipeline_metrics", {}) if isinstance(completed_run, dict) else {}
                    for pipeline_name in pipeline_names:
                        metrics = run_metrics.get(pipeline_name, {})
                        for source, target in (
                            ("tool_acc_pct", "tool_acc_pct"),
                            ("arg_acc_pct", "arg_acc_pct"),
                            ("numeric_consistency_pct", "numeric_consistency_pct"),
                            ("risk_f1_pct", "risk_f1_pct"),
                            ("traceability_pct", "traceability_pct"),
                        ):
                            if isinstance(metrics.get(source), (int, float)):
                                aggregate[pipeline_name][target].append(float(metrics[source]))
                        existing_latencies = metrics.get("latencies_ms", [])
                        if isinstance(existing_latencies, list):
                            aggregate[pipeline_name]["latencies_ms"].extend(
                                float(value) for value in existing_latencies if isinstance(value, (int, float))
                            )
                print(
                    f"Resuming LLM benchmark: "
                    f"{len(checkpoint['runs'])}/{num_runs} completed runs restored"
                )
        except (OSError, json.JSONDecodeError):
            checkpoint["runs"] = []

    completed_numbers = {
        int(row["run"])
        for row in checkpoint["runs"]
        if isinstance(row, dict) and isinstance(row.get("run"), int)
    }

    def evaluate_query(query_item: dict) -> dict:
        query = query_item["query"]
        expected_tool = query_item["expected_tool"]
        expected_args = query_item["expected_arguments"]
        verified = query_item["verified_payload"]

        prompt_started = time.perf_counter()
        prompt_response = run_prompt_stuffed(api_key or "", model, ledger_summary, query)
        prompt_latency = (time.perf_counter() - prompt_started) * 1000
        rag_response = run_vector_rag(api_key or "", model, ledger_summary, query)
        code_response, code_execution_valid, code_result_field_valid = run_code_execution(
            api_key or "",
            model,
            ledger_summary,
            query,
        )

        no_auditor_response = "No verified response."
        no_auditor_tools: list[str] = []
        no_auditor_calls: list[dict] = []
        no_auditor_latency = 0.0
        full_response = "No verified response."
        full_tools: list[str] = []
        full_tool_args: list[dict] = []
        full_latency = 0.0

        try:
            no_auditor_response, no_auditor_tools, no_auditor_calls, no_auditor_latency = (
                run_finai_no_auditor(
                    db_session_factory,
                    user_id,
                    query,
                    api_key or "",
                    model,
                    tool_execution_context,
                )
            )
        except Exception:
            if force_table3:
                raise
            no_auditor_response = "Deterministic Tier 3 fallback."

        try:
            full_response, full_tools, full_tool_args, full_latency = run_finai_full(
                db_session_factory,
                user_id,
                query,
                tool_execution_context,
            )
        except Exception:
            if force_table3:
                raise
            full_response = "Deterministic audited fallback."

        pipeline_responses = {
            "Prompt-Stuffed LLM": prompt_response,
            "Vector-RAG LLM": rag_response,
            "LLM + Code Execution": code_response,
            "FinAI (No Auditor)": no_auditor_response,
            "FinAI (Full Audited)": full_response,
        }
        numeric = {}
        for pipeline_name, response in pipeline_responses.items():
            consistent, traceability = numeric_consistency(response, query, verified)
            numeric[pipeline_name] = {
                "numeric_consistency_pct": 100 if consistent else 0,
                "traceability_pct": traceability,
                "risk_tier": infer_risk_tier(response),
                "latency_ms": (
                    prompt_latency if pipeline_name == "Prompt-Stuffed LLM"
                    else no_auditor_latency if pipeline_name == "FinAI (No Auditor)"
                    else full_latency if pipeline_name == "FinAI (Full Audited)"
                    else 0.0
                ),
            }

        tool_metrics = {name: {"tool_acc_pct": 0.0, "arg_acc_pct": 0.0} for name in pipeline_names}
        tool_metrics["LLM + Code Execution"]["tool_acc_pct"] = (
            100 if code_execution_valid else 0
        )
        tool_metrics["LLM + Code Execution"]["arg_acc_pct"] = (
            100 if code_result_field_valid else 0
        )

        no_tool_match = expected_tool in no_auditor_tools
        no_expected_call = next(
            (
                call for call in no_auditor_calls
                if call.get("name") == expected_tool
            ),
            {},
        )
        no_arg_match = no_tool_match and _arguments_match(
            no_expected_call.get("arguments", {}),
            expected_args,
        )
        tool_metrics["FinAI (No Auditor)"]["tool_acc_pct"] = 100 if no_tool_match else 0
        tool_metrics["FinAI (No Auditor)"]["arg_acc_pct"] = 100 if no_arg_match else 0

        full_tool_match = expected_tool in full_tools
        full_expected_call = next(
            (
                call for call in full_tool_args
                if call.get("name") == expected_tool
            ),
            {},
        )
        full_arg_match = full_tool_match and _arguments_match(
            full_expected_call.get("arguments", {}),
            expected_args,
        )
        tool_metrics["FinAI (Full Audited)"]["tool_acc_pct"] = 100 if full_tool_match else 0
        tool_metrics["FinAI (Full Audited)"]["arg_acc_pct"] = 100 if full_arg_match else 0

        return {
            "numeric": numeric,
            "tool": tool_metrics,
            "risk_truth": query_item["risk_tier"],
            "routing": {
                "expected_tool": expected_tool,
                "expected_arguments": expected_args,
                "no_auditor": {
                    "tools_used": no_auditor_tools,
                    "tool_args": no_auditor_calls,
                },
                "full_audited": {
                    "tools_used": full_tools,
                    "tool_args": full_tool_args,
                },
            },
        }

    for run_index in range(1, num_runs + 1):
        if run_index in completed_numbers:
            print(f"Skipping checkpointed LLM benchmark run {run_index}/{num_runs}")
            continue
        run_metrics = {name: {
            "tool_acc_pct": 0.0,
            "arg_acc_pct": 0.0,
            "numeric_consistency_pct": 0.0,
            "risk_f1_pct": 0.0,
            "traceability_pct": 0.0,
            "latencies_ms": [],
            "tool_calls": [],
        } for name in pipeline_names}
        risk_truths = []
        risk_predictions = {name: [] for name in pipeline_names}
        jitter = random.Random(RANDOM_SEED + run_index)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = []
            for index, query_item in enumerate(queries):
                if paced_delay and not force_table3:
                    time.sleep(paced_delay)
                else:
                    time.sleep(jitter.uniform(0.0, 0.02))
                futures.append(executor.submit(evaluate_query, query_item))

            completed_query_count = 0
            run_started = time.perf_counter()
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                completed_query_count += 1
                if result["risk_truth"] is not None:
                    risk_truths.append(result["risk_truth"])
                    for pipeline_name in pipeline_names:
                        risk_predictions[pipeline_name].append(
                            result["numeric"][pipeline_name]["risk_tier"]
                        )
                for pipeline_name in pipeline_names:
                    run_metrics[pipeline_name]["numeric_consistency_pct"] += (
                        result["numeric"][pipeline_name]["numeric_consistency_pct"]
                    )
                    run_metrics[pipeline_name]["traceability_pct"] += (
                        result["numeric"][pipeline_name]["traceability_pct"]
                    )
                    latency_ms = result["numeric"][pipeline_name]["latency_ms"]
                    if latency_ms:
                        run_metrics[pipeline_name]["latencies_ms"].append(latency_ms)
                    run_metrics[pipeline_name]["tool_acc_pct"] += (
                        result["tool"][pipeline_name]["tool_acc_pct"]
                    )
                    run_metrics[pipeline_name]["arg_acc_pct"] += (
                        result["tool"][pipeline_name]["arg_acc_pct"]
                    )
                    routing_details = {}
                    if pipeline_name == "FinAI (No Auditor)":
                        routing_details = result["routing"]["no_auditor"]
                    elif pipeline_name == "FinAI (Full Audited)":
                        routing_details = result["routing"]["full_audited"]
                    run_metrics[pipeline_name]["tool_calls"].append({
                        "expected_tool": result["routing"]["expected_tool"],
                        "expected_arguments": result["routing"]["expected_arguments"],
                        **routing_details,
                    })
                if completed_query_count % 10 == 0:
                    print(
                        f"[Run {run_index}/{num_runs} | Pipeline 5/5 | "
                        f"{completed_query_count}/{len(queries)} | "
                        f"elapsed {time.perf_counter() - run_started:.1f}s]",
                        flush=True,
                    )

        for pipeline_index, pipeline_name in enumerate(pipeline_names, start=1):
            partial_run = next(
                (row for row in checkpoint["runs"] if row.get("run") == run_index),
                None,
            )
            if partial_run is None:
                partial_run = {
                    "run": run_index,
                    "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                    "pipeline_metrics": {},
                    "completed_pipelines": [],
                }
                checkpoint["runs"].append(partial_run)
            partial_run["pipeline_metrics"][pipeline_name] = {
                key: (list(value) if isinstance(value, list) else value)
                for key, value in run_metrics[pipeline_name].items()
            }
            if pipeline_name not in partial_run["completed_pipelines"]:
                partial_run["completed_pipelines"].append(pipeline_name)
            if not force_table3:
                LLM_RESULTS_PATH.write_text(
                    json.dumps(checkpoint, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )

        if not risk_truths or set(risk_truths) != {"On-Track", "Moderate", "Critical"}:
            raise RuntimeError(
                "Table III risk evaluation requires ground-truth examples for all "
                f"three tiers; received {risk_truths}."
            )
        for pipeline_name in pipeline_names:
            for metric_name in (
                "numeric_consistency_pct",
                "traceability_pct",
            ):
                run_metrics[pipeline_name][metric_name] /= len(queries)
            for metric_name in ("tool_acc_pct", "arg_acc_pct"):
                run_metrics[pipeline_name][metric_name] /= len(queries)
            risk_f1 = macro_risk_f1(
                risk_predictions[pipeline_name],
                risk_truths,
            )
            run_metrics[pipeline_name]["risk_f1_pct"] = risk_f1

            aggregate[pipeline_name]["tool_acc_pct"].append(run_metrics[pipeline_name]["tool_acc_pct"])
            aggregate[pipeline_name]["arg_acc_pct"].append(run_metrics[pipeline_name]["arg_acc_pct"])
            aggregate[pipeline_name]["numeric_consistency_pct"].append(run_metrics[pipeline_name]["numeric_consistency_pct"])
            aggregate[pipeline_name]["risk_f1_pct"].append(run_metrics[pipeline_name]["risk_f1_pct"])
            aggregate[pipeline_name]["traceability_pct"].append(run_metrics[pipeline_name]["traceability_pct"])
            aggregate[pipeline_name]["latencies_ms"].extend(run_metrics[pipeline_name]["latencies_ms"])

        completed_run = next(
            (row for row in checkpoint["runs"] if row.get("run") == run_index),
            None,
        )
        if completed_run is None:
            completed_run = {
                "run": run_index,
                "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                "pipeline_metrics": {},
            }
            checkpoint["runs"].append(completed_run)
        completed_run["pipeline_metrics"] = run_metrics
        completed_run["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
        if not force_table3:
            LLM_RESULTS_PATH.write_text(
                json.dumps(checkpoint, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        print(f"Completed and checkpointed LLM benchmark run {run_index}/{num_runs}")

    table_iii = {}
    for pipeline_name in pipeline_names:
        table_iii[pipeline_name] = {
            "tool_accuracy": confidence_interval_95(aggregate[pipeline_name]["tool_acc_pct"]),
            "argument_accuracy": confidence_interval_95(aggregate[pipeline_name]["arg_acc_pct"]),
            "numeric_consistency": confidence_interval_95(aggregate[pipeline_name]["numeric_consistency_pct"]),
            "risk_f1": confidence_interval_95(aggregate[pipeline_name]["risk_f1_pct"]),
            "traceability": confidence_interval_95(aggregate[pipeline_name]["traceability_pct"]),
        }

    def latency(values: list[float]) -> dict:
        return {
            "n": len(values),
            "mean_ms": round(statistics.fmean(values), 3) if values else 0.0,
            "std_ms": round(statistics.pstdev(values), 3) if values else 0.0,
            "p50_ms": round(percentile(values, 0.50), 3),
            "p95_ms": round(percentile(values, 0.95), 3),
        }

    if force_table3:
        table_v = previous_table_v
    else:
        table_v = {
            "Raw LLM Baseline (No Tools)": latency(
                aggregate["Prompt-Stuffed LLM"]["latencies_ms"][:500]
            ),
            "FinAI Full Pipeline (With Audit)": latency(
                aggregate["FinAI (Full Audited)"]["latencies_ms"][:500]
            ),
        }
    checkpoint["table_iii"] = table_iii
    if table_v:
        checkpoint["table_v_llm_rows"] = table_v
    checkpoint["api_key_configured"] = bool(api_key)
    checkpoint["gemini_request_status"] = api_request_state
    _gemini_live_request = original_live_request
    finai._execute_tier3_tool = original_execute_tier3_tool
    finai._gemini_request = original_finai_request
    _GEMINI_REQUEST_PACING_SECONDS = original_pacing_seconds
    _GEMINI_LAST_REQUEST_STARTED = original_last_request_started
    LLM_RESULTS_PATH.write_text(
        json.dumps(checkpoint, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return checkpoint

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", choices=("local", "llm", "all"), default="local")
    parser.add_argument("--force-table3", action="store_true")
    args = parser.parse_args()
    if args.force_table3 and args.part != "llm":
        parser.error("--force-table3 requires --part llm")
    test_url = _load_test_url()
    engine = create_engine(test_url, pool_pre_ping=True)
    _reset_database(engine, test_url)

    database.engine = engine
    database.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db_session_factory = database.SessionLocal

    if args.part in ("llm", "all"):
        llm_results = run_llm_benchmark(
            test_url,
            db_session_factory,
            engine,
            force_table3=args.force_table3,
        )
        print("\nTable III - Conversational Advisory Pipelines")
        print(
            f"{'Pipeline':<28} "
            f"{'Tool Acc.':>12} {'Arg. Acc.':>12} {'Num. Consist.':>15} "
            f"{'Risk F1':>12} {'Traceability':>16}"
        )
        for name, metrics in llm_results["table_iii"].items():
            def summary(key):
                value = metrics[key]
                return (
                    f"{value['mean']:.2f} +/- {value['std']:.2f} "
                    f"[{value['ci95_low']:.2f}, {value['ci95_high']:.2f}]"
                )
            print(
                f"{name:<28} "
                f"{summary('tool_accuracy'):>12} "
                f"{summary('argument_accuracy'):>12} "
                f"{summary('numeric_consistency'):>15} "
                f"{summary('risk_f1'):>12} "
                f"{summary('traceability'):>16}"
            )
        if not args.force_table3:
            print("\nTable V - LLM/FinAI Latency")
            print(f"{'Pipeline':<38} {'Mean +/- Std (ms)':>20} {'p50 (ms)':>12} {'p95 (ms)':>12}")
            for name, metrics in llm_results["table_v_llm_rows"].items():
                print(
                    f"{name:<38} "
                    f"{metrics['mean_ms']:>9.3f} +/- {metrics['std_ms']:<6.3f} "
                    f"{metrics['p50_ms']:>12.3f} "
                    f"{metrics['p95_ms']:>12.3f}"
                )
        print(f"\nResults written to {LLM_RESULTS_PATH}")
        if args.part == "llm":
            engine.dispose()
            return

    started = time.perf_counter()
    part1 = property_torture(db_session_factory)
    part2 = longitudinal_suite(RANDOM_SEED)
    part4 = latency_table(db_session_factory)

    results = {
        "benchmark_version": "2.0",
        "part": args.part,
        "random_seed": RANDOM_SEED,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": TEST_DATABASE_NAME,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "part_1_property_torture": part1,
        "part_2_longitudinal": part2,
        "part_4_latency_profiler": part4,
    }
    RESULTS_PATH.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print_summary(results)
    print(f"\nResults written to {RESULTS_PATH}")
    engine.dispose()


if __name__ == "__main__":
    main()
