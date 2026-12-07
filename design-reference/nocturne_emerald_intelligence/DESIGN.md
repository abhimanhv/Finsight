---
name: Nocturne Emerald Intelligence
colors:
  surface: '#0f131d'
  surface-dim: '#0f131d'
  surface-bright: '#353944'
  surface-container-lowest: '#0a0e18'
  surface-container-low: '#171b26'
  surface-container: '#1c1f2a'
  surface-container-high: '#262a35'
  surface-container-highest: '#313540'
  on-surface: '#dfe2f1'
  on-surface-variant: '#bbcabf'
  inverse-surface: '#dfe2f1'
  inverse-on-surface: '#2c303b'
  outline: '#86948a'
  outline-variant: '#3c4a42'
  surface-tint: '#4edea3'
  primary: '#4edea3'
  on-primary: '#003824'
  primary-container: '#10b981'
  on-primary-container: '#00422b'
  inverse-primary: '#006c49'
  secondary: '#bdc2ff'
  on-secondary: '#131e8c'
  secondary-container: '#2f3aa3'
  on-secondary-container: '#a8afff'
  tertiary: '#45dfa4'
  on-tertiary: '#003825'
  tertiary-container: '#00b982'
  on-tertiary-container: '#00422c'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#6ffbbe'
  primary-fixed-dim: '#4edea3'
  on-primary-fixed: '#002113'
  on-primary-fixed-variant: '#005236'
  secondary-fixed: '#e0e0ff'
  secondary-fixed-dim: '#bdc2ff'
  on-secondary-fixed: '#000767'
  on-secondary-fixed-variant: '#2f3aa3'
  tertiary-fixed: '#68fcbf'
  tertiary-fixed-dim: '#45dfa4'
  on-tertiary-fixed: '#002114'
  on-tertiary-fixed-variant: '#005137'
  background: '#0f131d'
  on-background: '#dfe2f1'
  surface-variant: '#313540'
typography:
  headline-xl:
    fontFamily: Inter
    fontSize: 36px
    fontWeight: '700'
    lineHeight: 44px
  headline-lg:
    fontFamily: Inter
    fontSize: 28px
    fontWeight: '700'
    lineHeight: 36px
  headline-md:
    fontFamily: Inter
    fontSize: 22px
    fontWeight: '600'
    lineHeight: 28px
  headline-sm:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '600'
    lineHeight: 24px
  currency-display:
    fontFamily: Inter
    fontSize: 32px
    fontWeight: '700'
    lineHeight: 38px
  currency-large:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
  currency-body:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '600'
    lineHeight: 24px
  body-lg:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
  body-sm:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
  label-md:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '600'
    lineHeight: 16px
  label-sm:
    fontFamily: Inter
    fontSize: 11px
    fontWeight: '600'
    lineHeight: 14px
  label-caps:
    fontFamily: Inter
    fontSize: 10px
    fontWeight: '700'
    lineHeight: 12px
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  gutter: 1rem
  margin: 1rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2rem
---

## Brand & Style
The design system targets upwardly mobile, digitally native Indian professionals and investors demanding precision, financial clarity, and forward-looking wealth intelligence. The emotional tenor is institutional reliability paired with executive autonomy—reassuring, sophisticated, and hyper-focused.

The design movement combines **Tailored Dark Minimalism** with **Selective Precision Glassmorphism**. Dark fields minimize cognitive fatigue across high-density financial sessions, while luminous emerald and kinetic lavender glass surfaces isolate algorithmic projections and high-value transactions. Skeuomorphic weight is discarded in favor of sharp micro-borders, deep-layered obsidian surfaces, and controlled luminescence.

## Colors
The palette leverages a low-albedo, deep-space chromatic hierarchy engineered for contrast and readability under varied outdoor lighting conditions:

- **Surface System**:
  - Base Viewport Canvas: `#0B0F19` (Deep Midnight)
  - Secondary Structural Fill: `#111827` (Layered Navy)
  - Elevated Container: `#171B26` with hairline boundary `rgba(255, 255, 255, 0.08)`
  - Frosted Translucent Glass: `rgba(17, 24, 39, 0.72)` paired with `backdrop-filter: blur(16px)`

- **Accent & Status Hierarchy**:
  - Primary Fiscal Action & Wealth Positive: `#10B981` (Emerald). Used for dominant calls to action, confirmed UPI mandates, and net-worth growth.
  - Kinetic Delta Accent: `#34D399` (Bright Emerald) strictly for upward delta figures, tick indicators, and active toggle track fills.
  - Machine Intelligence: `#818CF8` (Secondary Lavender) reserved exclusively for automated advice, pattern recognition banners, and smart categorization pills.
  - Expense & Critical Outflow: `#EF4444` (Base Coral) with `#F87171` (Muted Coral) for inline warning text and downward trendlines.

- **Typography & Structural Contrast**:
  - Primary Text: `#F9FAFB` (98% contrast against canvas)
  - Secondary Support Text: `#94A3B8`
  - Slate Micro-labels: `#64748B`
  - Interior Dividers: `rgba(255, 255, 255, 0.06)`

## Typography
Built entirely on `Inter`, the type scale prioritizes numerical scannability, vertical alignment across variable Indian Rupee (`₹`) symbols, and legibility at compact mobile viewports.

- **Indian Rupee Formatting**: Currency figures must enforce tabular figures (`font-variant-numeric: tabular-nums`). The `₹` symbol should match the baseline and weight of the adjacent integer to prevent vertical clipping.
- **Letter Spacing**:
  - Display metrics (`headline-xl`, `currency-display`): `-0.025em` for condensed, modern architectural gravity.
  - Micro-metadata (`label-caps`): `+0.06em` uppercase tracking for legibility against dark slate surfaces.
- **Visual Weight**: Financial metrics must utilize weight 600 or 700 to immediately draw gaze priority away from non-actionable descriptive labels.

## Layout & Spacing
The layout adheres strictly to an 8-point base spatial rhythm, optimized around a standard 390px mobile viewport (iPhone 14/15/16 standard baseline):

- **Grid & Margins**: A single-column vertical flow bounded by a fixed outer canvas gutter and margin of `16px` (`1rem`). On inner cards, elements align to an internal 4-column sub-grid with `12px` gutters.
- **Screen Bounds**:
  - Canvas Edge Margins: `16px` left and right.
  - Safe Area Top: System Status Bar + `12px` padding buffer.
  - Floating Bottom Dock Clearance: Bottom scroll containers require an artificial terminal padding of `96px` to prevent interactive occlusions.
- **Vertical Rhythm**:
  - Sibling elements within a card: `space-xs` (4px) or `space-sm` (8px).
  - Component-to-component vertical gaps: `space-md` (16px).
  - Major section clusters (e.g., Accounts vs AI Insights feed): `space-lg` (24px) to `space-xl` (32px).

## Elevation & Depth
Depth is produced through tonal layering and selective backdrop blur rather than heavy skeuomorphic cast shadows:

- **Level 0 (Canvas)**: `#0B0F19` flat baseline.
- **Level 1 (Sub-tier/Recessed)**: `#111827` without border, used for transaction rows, toggle wells, and secondary grouped containers.
- **Level 2 (Cards & Modules)**: `#171B26` layered with a crisp `1px` outer hairline border of `rgba(255, 255, 255, 0.08)`. An ultra-diffuse ambient shadow is applied: `0 8px 24px -4px rgba(0, 0, 0, 0.45)`.
- **Level 3 (Interactive Floating Dock & Overlays)**: Surface composed of `rgba(23, 27, 38, 0.75)` supported by `backdrop-filter: blur(20px)` and an illuminated top rim: `1px solid rgba(255, 255, 255, 0.12)`. Ambient glow: `0 12px 32px -6px rgba(0, 0, 0, 0.6)`.
- **Intelligence Glow**: AI-driven surfaces receive an accent edge light: a subtle unilateral gradient border flowing from `#818CF8` (opacity 0.3) at top-left to transparent at bottom-right.

## Shapes
A unified radius structure governs all structural boundaries:

- **Base Radius (`0.5rem` / 8px)**: Segmented controls, input fields, notification badges, and compact data chips.
- **Large Radius (`1rem` / 16px)**: Standard elevated financial cards, transaction summaries, and modal view containers.
- **Pill Radius (`9999px`)**: Primary action buttons, intelligent tags, floating bottom navigation dock, status indicators, and currency category filters.

## Components

### 1. Navigation Header
- **Top Header**: Anchored at screen top, displaying an emerald geometric vector emblem paired with a bold, condensed `FinSight` logomark.
- **Action Trays**: Right-aligned cluster housing a notification bell with an active unread indicator (`#10B981` dot, 6px diameter with 2px canvas knockout border) and a circular 32px user avatar ringed in a 1.5px `#171B26` border.
- **Simulation Tag**: Discreet test/sandbox indicator positioned adjacent to the profile avatar: a pill badge displaying `SANDBOX` in `label-caps` (`#94A3B8`), backed by `rgba(255, 255, 255, 0.04)` and a `1px` border of `rgba(255, 255, 255, 0.08)`.

### 2. Floating Bottom Dock
- **Structure**: A suspended capsule pinned `16px` above the home indicator, sized at `358px` width.
- **Material**: Glassmorphic frosted obsidian (`rgba(23, 27, 38, 0.8)` with `backdrop-filter: blur(20px)`), enclosed by `border: 1px solid rgba(255, 255, 255, 0.12)`.
- **Tabs (5-Slot)**:
  - `Home`: Overview dashboard.
  - `Payments`: UPI scan, split bill, account transfers.
  - `FinAI`: Centerpiece neural intelligence tab, adorned with a permanent micro-gradient lavender ring (`#818CF8`).
  - `Insights`: Cash flow, analytics, budget utilization.
  - `Goals`: Wealth tracking, investments, FD/RD mandates.
- **States**: Inactive tabs render at `#64748B`; active states transition to `#10B981` (or `#818CF8` for FinAI) accompanied by a 4px illuminated dot directly below the icon.

### 3. Buttons & Interactive Controls
- **Primary CTA**: Full-width or inline rounded pill with `#10B981` solid fill, text `#0B0F19` in `label-md`. Active tap invokes scale down to `0.98` and a subtle inner shadow.
- **Secondary AI Action**: Filled with `rgba(129, 140, 248, 0.12)` accompanied by a border of `rgba(129, 140, 248, 0.3)` and `#818CF8` text.
- **Ghost/Tertiary**: Borderless, displaying `#94A3B8` text, shifting to `#F9FAFB` on press.

### 4. Cards & Financial Modules
- **Metric Cards**: Layered surface (`#171B26`) with 16px padding. Upper row contains metric label (`body-sm`, `#94A3B8`) and category chip; center row contains large monetary balance with explicit `₹` symbol in `currency-display` (`#F9FAFB`); bottom row displays positive/negative deltas using `#34D399` or `#F87171`.
- **AI Recommendation Module**: Bordered with a radial-gradient perimeter accentuating `#818CF8`. Features a leading sparkle glyph, dynamic prose insights, and actionable split-choice triggers.

### 5. Form Elements & Inputs
- **Currency Entry**: Left-aligned, non-editable `₹` sign anchored at 32px height in `#64748B`, numeric value typed in `#F9FAFB`.
- **Field Wells**: `#111827` solid background, 12px vertical padding, 16px horizontal padding. Border default `rgba(255, 255, 255, 0.08)`, shifting to solid `#10B981` on active focus.

### 6. Chips & Data Badges
- **Pill Tags**: 6px vertical padding, 12px horizontal padding. Default category: background `#111827`, text `#94A3B8`. Positive delta badge: `rgba(16, 185, 129, 0.12)` background with `#34D399` text.