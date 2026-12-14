from pathlib import Path

app_path = Path("app.py")
app = app_path.read_text()

if "def activate_plan():" in app:
    raise SystemExit("Investment routes already exist. Installation stopped to avoid duplication.")

# Add imports
if "from datetime import date" not in app:
    app = app.replace(
        "import re",
        "import re\nfrom datetime import date\nfrom decimal import Decimal, InvalidOperation"
    )

# Add database setup and investment routes before withdrawal route
marker = '@app.route("/withdraw", methods=["GET", "POST"])'
if marker not in app:
    raise SystemExit("Could not find withdrawal route. No changes saved.")

new_code = r'''

PLAN_CATALOGUE = {
    "VIP 2":  (7000, Decimal("3000"), Decimal("9000"), 3, 2),
    "VIP 3":  (10000, Decimal("3000"), Decimal("15000"), 5, 3),
    "VIP 4":  (15000, Decimal("3214.29"), Decimal("22500"), 7, 3),
    "VIP 5":  (20000, Decimal("4285.71"), Decimal("30000"), 7, 3),
    "VIP 6":  (30000, Decimal("6428.57"), Decimal("45000"), 7, 3),
    "VIP 7":  (40000, Decimal("8571.43"), Decimal("60000"), 7, 3),
    "VIP 8":  (50000, Decimal("10714.29"), Decimal("75000"), 7, 3),
    "VIP 9":  (75000, Decimal("16071.43"), Decimal("112500"), 7, 3),
    "VIP 10": (100000, Decimal("21428.57"), Decimal("150000"), 7, 3),
    "VIP 11": (150000, Decimal("32142.86"), Decimal("225000"), 7, 3),
    "VIP 12": (200000, Decimal("42857.14"), Decimal("300000"), 7, 3),
    "VIP 13": (300000, Decimal("64285.71"), Decimal("400000"), 7, 3),
    "VIP 14": (400000, Decimal("85714.29"), Decimal("600000"), 7, 3),
    "VIP 15": (500000, Decimal("107142.86"), Decimal("750000"), 7, 3),
}


def ensure_investment_schema():
    """Add investment accounting fields without deleting existing records."""
    statements = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS withdrawal_balance NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE investments ADD COLUMN IF NOT EXISTS daily_return NUMERIC(12,2) NOT NULL DEFAULT 0",
        "ALTER TABLE investments ADD COLUMN IF NOT EXISTS total_return NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE investments ADD COLUMN IF NOT EXISTS duration_days INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE investments ADD COLUMN IF NOT EXISTS claimed_total NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE investments ADD COLUMN IF NOT EXISTS last_claim_date DATE",
        "ALTER TABLE reward_claim ADD COLUMN IF NOT EXISTS claim_date DATE",
        """CREATE UNIQUE INDEX IF NOT EXISTS reward_claim_one_per_day
           ON reward_claim (investment_id, claim_date)
           WHERE claim_date IS NOT NULL"""
    ]
    for statement in statements:
        db.session.execute(text(statement))
    db.session.commit()


@app.route("/activate-plan", methods=["POST"])
def activate_plan():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    plan_name = request.form.get("plan", "").strip()
    if plan_name not in PLAN_CATALOGUE:
        return "Invalid investment plan.", 400

    price, daily, total, days, limit = PLAN_CATALOGUE[plan_name]

    try:
        ensure_investment_schema()

        # Lock the member's wallet to prevent simultaneous double spending.
        member = db.session.execute(
            text("SELECT balance FROM users WHERE id=:uid FOR UPDATE"),
            {"uid": user_id}
        ).mappings().first()

        if not member:
            db.session.rollback()
            return redirect(url_for("login"))

        current_balance = Decimal(str(member["balance"] or 0))
        if current_balance < Decimal(price):
            db.session.rollback()
            return (
                f"Insufficient deposit balance. {plan_name} costs "
                f"₦{price:,.2f}. Your balance is ₦{current_balance:,.2f}. "
                f"<a href='/plans'>Back to plans</a>",
                400
            )

        purchased = db.session.execute(
            text("""
                SELECT COUNT(*) AS total
                FROM investments
                WHERE user_id=:uid AND plan=:plan
                  AND status='ACTIVE'
            """),
            {"uid": user_id, "plan": plan_name}
        ).mappings().first()["total"]

        if purchased >= limit:
            db.session.rollback()
            return (
                f"You have reached the purchase limit for {plan_name}. "
                f"<a href='/plans'>Back to plans</a>",
                400
            )

        debit = db.session.execute(
            text("""
                UPDATE users
                SET balance = balance - :price
                WHERE id=:uid AND balance >= :price
                RETURNING balance
            """),
            {"price": price, "uid": user_id}
        ).first()

        if not debit:
            db.session.rollback()
            return "Your deposit balance changed. Please try again.", 409

        db.session.execute(
            text("""
                INSERT INTO investments
                    (user_id, plan, amount, status, created_at,
                     daily_return, total_return, duration_days, claimed_total)
                VALUES
                    (:uid, :plan, :amount, 'ACTIVE', NOW(),
                     :daily, :total, :days, 0)
            """),
            {
                "uid": user_id,
                "plan": plan_name,
                "amount": price,
                "daily": daily,
                "total": total,
                "days": days
            }
        )

        db.session.commit()
        return redirect(url_for("my_investments"))

    except Exception:
        db.session.rollback()
        app.logger.exception("Investment activation failed")
        return "Could not activate this plan. No payment was taken. Please try again.", 503


@app.route("/my-investments")
def my_investments():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    try:
        ensure_investment_schema()

        investments = db.session.execute(
            text("""
                SELECT id, plan, amount, daily_return, total_return,
                       duration_days, claimed_total, status, created_at,
                       last_claim_date
                FROM investments
                WHERE user_id=:uid
                ORDER BY id DESC
            """),
            {"uid": user_id}
        ).mappings().all()

        withdrawal = db.session.execute(
            text("SELECT withdrawal_balance FROM users WHERE id=:uid"),
            {"uid": user_id}
        ).scalar() or 0

        return render_template(
            "my_investments.html",
            investments=investments,
            withdrawal_balance=withdrawal,
            today=date.today()
        )
    except Exception:
        db.session.rollback()
        app.logger.exception("Could not load investments")
        return "Could not load your investments. Please try again.", 503


@app.route("/claim-return/<int:investment_id>", methods=["POST"])
def claim_return(investment_id):
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    try:
        ensure_investment_schema()

        investment = db.session.execute(
            text("""
                SELECT id, plan, daily_return, total_return, duration_days,
                       claimed_total, status, created_at, last_claim_date
                FROM investments
                WHERE id=:iid AND user_id=:uid
                FOR UPDATE
            """),
            {"iid": investment_id, "uid": user_id}
        ).mappings().first()

        if not investment:
            db.session.rollback()
            return "Investment not found.", 404

        if investment["status"] != "ACTIVE":
            db.session.rollback()
            return "This investment is not active.", 400

        today = date.today()
        if investment["last_claim_date"] == today:
            db.session.rollback()
            return "You have already claimed today's return for this investment.", 400

        start_date = investment["created_at"].date()
        elapsed_days = (today - start_date).days
        if elapsed_days < 0 or elapsed_days >= investment["duration_days"]:
            db.session.execute(
                text("UPDATE investments SET status='COMPLETED' WHERE id=:iid"),
                {"iid": investment_id}
            )
            db.session.commit()
            return redirect(url_for("my_investments"))

        daily = Decimal(str(investment["daily_return"]))
        total = Decimal(str(investment["total_return"]))
        earned = Decimal(str(investment["claimed_total"] or 0))
        remaining = total - earned
        claim_amount = min(daily, remaining)

        if claim_amount <= 0:
            db.session.execute(
                text("UPDATE investments SET status='COMPLETED' WHERE id=:iid"),
                {"iid": investment_id}
            )
            db.session.commit()
            return redirect(url_for("my_investments"))

        # Unique index also protects against duplicate claims.
        db.session.execute(
            text("""
                INSERT INTO reward_claim
                    (user_id, investment_id, amount, status, created_at, claim_date)
                VALUES (:uid, :iid, :amount, 'CLAIMED', NOW(), :claim_date)
            """),
            {
                "uid": user_id,
                "iid": investment_id,
                "amount": claim_amount,
                "claim_date": today
            }
        )

        db.session.execute(
            text("""
                UPDATE users
                SET withdrawal_balance = COALESCE(withdrawal_balance, 0) + :amount
                WHERE id=:uid
            """),
            {"amount": claim_amount, "uid": user_id}
        )

        new_earned = earned + claim_amount
        new_status = "COMPLETED" if new_earned >= total or elapsed_days + 1 >= investment["duration_days"] else "ACTIVE"

        db.session.execute(
            text("""
                UPDATE investments
                SET claimed_total=:earned,
                    last_claim_date=:claim_date,
                    status=:status
                WHERE id=:iid
            """),
            {
                "earned": new_earned,
                "claim_date": today,
                "status": new_status,
                "iid": investment_id
            }
        )

        db.session.commit()
        return redirect(url_for("my_investments"))

    except Exception:
        db.session.rollback()
        app.logger.exception("Daily investment claim failed")
        return "Claim could not be completed. Please try again.", 503

'''

app = app.replace(marker, new_code + "\n\n" + marker, 1)

# Update dashboard route to load the separate withdrawal balance and totals.
old_dashboard = '''    result = db.session.execute(
        text("SELECT balance FROM users WHERE id = :uid"),
        {"uid": user_id}
    ).mappings().first()

    if not result:
        session.clear()
        return redirect(url_for("login"))

    deposit_balance = result["balance"] or 0

    return render_template(
        "dashboard.html",
        deposit_balance=deposit_balance,
        withdrawal_balance=0
    )'''

new_dashboard = '''    ensure_investment_schema()

    result = db.session.execute(
        text("""
            SELECT balance, withdrawal_balance
            FROM users WHERE id = :uid
        """),
        {"uid": user_id}
    ).mappings().first()

    if not result:
        session.clear()
        return redirect(url_for("login"))

    totals = db.session.execute(
        text("""
            SELECT
                COALESCE(SUM(amount), 0) AS invested,
                COALESCE(SUM(claimed_total), 0) AS earned
            FROM investments
            WHERE user_id=:uid
        """),
        {"uid": user_id}
    ).mappings().first()

    return render_template(
        "dashboard.html",
        deposit_balance=result["balance"] or 0,
        withdrawal_balance=result["withdrawal_balance"] or 0,
        total_investment=totals["invested"] or 0,
        total_earnings=totals["earned"] or 0
    )'''

if old_dashboard not in app:
    raise SystemExit("Dashboard route did not match expected code. app.py was not saved.")
app = app.replace(old_dashboard, new_dashboard, 1)

app_path.write_text(app)
print("Investment routes and dashboard updated.")
