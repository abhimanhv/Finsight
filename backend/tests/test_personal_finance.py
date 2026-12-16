from datetime import date, datetime, timezone
from fastapi.testclient import TestClient

from app.main import app
from app.models import Category, TransactionType
from test_transactions import db_session, migrated_test_database  # noqa: F401

TEST_JWT_SECRET = "test-only-jwt-secret-that-is-at-least-thirty-two-characters"


def _user_client(monkeypatch, email="user.pf@example.com", phone="+919123456780"):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "display_name": "PF User",
            "phone": phone,
            "password": "a-long-test-password",
        },
    )
    assert response.status_code == 201
    return client, {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_category_autoseeding_custom_creation_and_duplicate_rejection(db_session, monkeypatch):
    client, headers = _user_client(monkeypatch, "cat.user@example.com", "+919123456781")

    # 1. First GET seeds default categories
    res = client.get("/api/categories", headers=headers)
    assert res.status_code == 200
    categories = res.json()
    assert len(categories) == 8
    names = [c["name"] for c in categories]
    assert "Food" in names
    assert "Utilities" in names
    food_cat = next(c for c in categories if c["name"] == "Food")
    assert food_cat["is_system"] is True

    # 2. Cannot delete system category
    del_sys = client.delete(f"/api/categories/{food_cat['id']}", headers=headers)
    assert del_sys.status_code == 400

    # 3. Create custom category
    custom = client.post(
        "/api/categories",
        headers=headers,
        json={"name": "Gaming", "kind": "expense", "icon_symbol": "🎮", "color_hex": "#6366F1"},
    )
    assert custom.status_code == 201
    custom_data = custom.json()
    assert custom_data["name"] == "Gaming"
    assert custom_data["is_system"] is False

    # 4. Duplicate name rejected with 409 (case-insensitive)
    dup = client.post(
        "/api/categories",
        headers=headers,
        json={"name": "  gaming  ", "kind": "expense"},
    )
    assert dup.status_code == 409

    # 5. Delete custom category
    del_custom = client.delete(f"/api/categories/{custom_data['id']}", headers=headers)
    assert del_custom.status_code == 204


def test_budget_creation_live_spending_and_alert_notification(db_session, monkeypatch):
    client, headers = _user_client(monkeypatch, "budget.user@example.com", "+919123456782")

    now = datetime.now(timezone.utc)
    current_month = now.strftime("%Y-%m")

    # Get wallet
    accounts = client.get("/api/accounts", headers=headers).json()
    wallet_id = accounts[0]["id"]

    # Fund the wallet
    deposit = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 1000000,  # ₹10,000
            "destination_account_id": wallet_id,
            "idempotency_key": "fund-wallet-budget",
        },
    )
    assert deposit.status_code == 201

    # Get categories to obtain category_id for Food
    cats = client.get("/api/categories", headers=headers).json()
    food_cat = next(c for c in cats if c["name"] == "Food")

    # Spend ₹8,500 on Food
    spend = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "WITHDRAWAL",
            "amount_paise": 850000,  # ₹8,500
            "source_account_id": wallet_id,
            "category_id": food_cat["id"],
            "description": "Food groceries",
            "idempotency_key": "spend-food-budget",
        },
    )
    assert spend.status_code == 201

    # Create budget for Food: limit ₹10,000 with 80% threshold
    budget_res = client.post(
        "/api/budgets",
        headers=headers,
        json={
            "category_name": "Food",
            "month_key": current_month,
            "limit_paise": 1000000,
            "alert_threshold_pct": 80,
        },
    )
    assert budget_res.status_code == 201
    b_data = budget_res.json()
    assert b_data["spent_paise"] == 850000
    assert b_data["remaining_paise"] == 150000
    assert b_data["utilization_pct"] == 85.0
    assert b_data["is_over_threshold"] is True

    # Automatic budget alert notification should have been generated
    notifs_res = client.get("/api/notifications", headers=headers)
    assert notifs_res.status_code == 200
    notifs = notifs_res.json()["notifications"]
    assert len(notifs) >= 1
    alert_notif = next(n for n in notifs if n["type"] == "budget_alert")
    assert "Food" in alert_notif["title"]
    assert alert_notif["is_read"] is False

    # Mark notification read
    read_res = client.patch(f"/api/notifications/{alert_notif['id']}/read", headers=headers)
    assert read_res.status_code == 200
    assert read_res.json()["is_read"] is True

    # Read all notifications
    read_all = client.post("/api/notifications/read-all", headers=headers)
    assert read_all.status_code == 200


def test_recurring_expense_crud_and_toggle(db_session, monkeypatch):
    client, headers = _user_client(monkeypatch, "recurring.user@example.com", "+919123456783")

    today = date.today().isoformat()

    # 1. Create recurring
    created = client.post(
        "/api/recurring",
        headers=headers,
        json={
            "title": "Netflix Premium",
            "category_name": "Entertainment",
            "amount_paise": 64900,
            "cadence": "monthly",
            "next_due_date": today,
        },
    )
    assert created.status_code == 201
    rec_id = created.json()["id"]
    assert created.json()["is_active"] is True

    # 2. List recurring
    rec_list = client.get("/api/recurring", headers=headers)
    assert rec_list.status_code == 200
    assert len(rec_list.json()) == 1

    # 3. Toggle inactive
    patched = client.patch(
        f"/api/recurring/{rec_id}",
        headers=headers,
        json={"is_active": False, "amount_paise": 69900},
    )
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False
    assert patched.json()["amount_paise"] == 69900

    # 4. Delete
    deleted = client.delete(f"/api/recurring/{rec_id}", headers=headers)
    assert deleted.status_code == 204
    assert len(client.get("/api/recurring", headers=headers).json()) == 0


def test_savings_goals_contributions_milestones_and_isolation(db_session, monkeypatch):
    client_a, headers_a = _user_client(monkeypatch, "user.a@example.com", "+919123456784")
    client_b, headers_b = _user_client(monkeypatch, "user.b@example.com", "+919123456785")

    # 1. User A creates a savings goal for ₹10,000 target with 0 current
    goal_res = client_a.post(
        "/api/goals",
        headers=headers_a,
        json={
            "name": "Japan Trip",
            "category": "travel",
            "target_paise": 1000000,  # ₹10,000
            "current_paise": 0,
            "deadline_label": "Dec 2026",
            "monthly_pace_paise": 200000,
            "icon_symbol": "✈",
        },
    )
    assert goal_res.status_code == 201
    goal = goal_res.json()
    goal_id = goal["id"]
    assert goal["progress_pct"] == 0.0
    assert goal["status"] == "active"

    # 2. Cross-user isolation: User B cannot see or contribute to User A's goal
    goals_b = client_b.get("/api/goals", headers=headers_b).json()
    assert len(goals_b) == 0
    contrib_b = client_b.post(
        f"/api/goals/{goal_id}/contribute",
        headers=headers_b,
        json={"amount_paise": 50000},
    )
    assert contrib_b.status_code == 404

    # 3. User A contributes ₹6,000 (crosses 50% milestone)
    contrib_1 = client_a.post(
        f"/api/goals/{goal_id}/contribute",
        headers=headers_a,
        json={"amount_paise": 600000},
    )
    assert contrib_1.status_code == 200
    assert contrib_1.json()["current_paise"] == 600000
    assert contrib_1.json()["progress_pct"] == 60.0
    assert contrib_1.json()["status"] == "active"

    notifs_a = client_a.get("/api/notifications", headers=headers_a).json()["notifications"]
    milestone_50 = next((n for n in notifs_a if "Goal Halfway" in n["title"]), None)
    assert milestone_50 is not None

    # 4. User A contributes another ₹4,500 (crosses 100% milestone & completes)
    contrib_2 = client_a.post(
        f"/api/goals/{goal_id}/contribute",
        headers=headers_a,
        json={"amount_paise": 450000},
    )
    assert contrib_2.status_code == 200
    assert contrib_2.json()["current_paise"] == 1050000
    assert contrib_2.json()["status"] == "completed"

    notifs_a2 = client_a.get("/api/notifications", headers=headers_a).json()["notifications"]
    milestone_100 = next((n for n in notifs_a2 if "Goal Achieved" in n["title"]), None)
    assert milestone_100 is not None


def test_transaction_metadata_patch_preserves_amount_paise(db_session, monkeypatch):
    client, headers = _user_client(monkeypatch, "tx.patch@example.com", "+919123456786")

    accounts = client.get("/api/accounts", headers=headers).json()
    wallet_id = accounts[0]["id"]

    # Create transaction
    deposit = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 500000,
            "destination_account_id": wallet_id,
            "idempotency_key": "patch-test-tx-1",
            "description": "Initial deposit",
        },
    )
    assert deposit.status_code == 201
    tx_id = deposit.json()["id"]
    orig_amount = deposit.json()["amount_paise"]
    assert orig_amount == 500000

    # Create custom category
    cat = client.post(
        "/api/categories",
        headers=headers,
        json={"name": "Freelance", "kind": "income"},
    ).json()

    # PATCH note and category_id
    patched = client.patch(
        f"/api/transactions/{tx_id}",
        headers=headers,
        json={"note": "Updated freelance payment", "category_id": cat["id"]},
    )
    assert patched.status_code == 200
    patched_data = patched.json()
    assert patched_data["note"] == "Updated freelance payment"
    assert patched_data["category_id"] == cat["id"]
    # Verify amount_paise is completely untouched
    assert patched_data["amount_paise"] == 500000

    # Ensure forbidden fields cannot be passed
    forbid = client.patch(
        f"/api/transactions/{tx_id}",
        headers=headers,
        json={"amount_paise": 999999},
    )
    assert forbid.status_code == 422


def test_budget_spent_excludes_internal_transfer_and_includes_cash_expense(db_session, monkeypatch):
    client, headers = _user_client(monkeypatch, "budget.transfer@example.com", "+919123456799")
    wallet = client.get("/api/accounts", headers=headers).json()[0]
    savings = client.post(
        "/api/accounts",
        headers=headers,
        json={"account_type": "SAVINGS", "name": "Goal Vault", "masked_number": "9012"},
    ).json()

    categories = client.get("/api/categories", headers=headers).json()
    food_cat = next(c for c in categories if c["name"] == "Food")
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")

    budget = client.post(
        "/api/budgets",
        headers=headers,
        json={"category_name": "Food", "month_key": month_key, "limit_paise": 50_000},
    )
    assert budget.status_code == 201

    assert client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 100_000,
            "destination_account_id": wallet["id"],
            "idempotency_key": "budget-seed",
        },
    ).status_code == 201

    # Internal transfer even if tagged with Food category must NOT count as category spending
    transfer = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "TRANSFER",
            "amount_paise": 30_000,
            "source_account_id": wallet["id"],
            "destination_account_id": savings["id"],
            "category_id": food_cat["id"],
            "idempotency_key": "budget-transfer-excluded",
        },
    )
    assert transfer.status_code == 201

    # Cash expense tagged with Food category MUST count toward category spending
    from sqlalchemy import select
    from app import models

    user_obj = db_session.scalar(
        select(models.User).where(models.User.email == "budget.transfer@example.com")
    )
    assert user_obj is not None
    db_session.add(
        models.Transaction(
            user_id=user_obj.id,
            transaction_type=TransactionType.CASH_EXPENSE,
            status=models.TransactionStatus.POSTED,
            amount_paise=12_000,
            category_id=food_cat["id"],
            description="Cash street food",
            transacted_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    # Withdrawal tagged with Food also counts
    withdrawal = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "transaction_type": "WITHDRAWAL",
            "amount_paise": 5_000,
            "source_account_id": wallet["id"],
            "category_id": food_cat["id"],
            "idempotency_key": "budget-withdrawal",
        },
    )
    assert withdrawal.status_code == 201

    budgets = client.get(f"/api/budgets?month_key={month_key}", headers=headers).json()
    food_budget = next(b for b in budgets if b["category_name"] == "Food")
    assert food_budget["spent_paise"] == 17_000
    assert food_budget["remaining_paise"] == 33_000

    overview = client.get(f"/api/insights/overview?month={month_key}", headers=headers).json()
    assert overview["cashflow"]["inflow_paise"] == 100_000
    assert overview["cashflow"]["outflow_paise"] == 17_000
