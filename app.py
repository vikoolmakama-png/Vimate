import os
from flask import Flask, render_template, request, session, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
import secrets
import string
import re
from datetime import date
from decimal import Decimal, InvalidOperation

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or "temporary-development-key-change-me"
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(120), unique=True, nullable=False)
    fullname = db.Column(db.String(120), nullable=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(30), unique=True, nullable=False, index=True)
    password = db.Column(db.String(255), nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)
    referral_code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    referred_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())


def make_username(fullname):
    base = re.sub(r"[^a-zA-Z0-9]", "", fullname.lower()) or "member"

    while True:
        username = base + str(secrets.randbelow(900000) + 100000)
        if not User.query.filter_by(username=username).first():
            return username


def make_referral_code():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = "VIM" + "".join(secrets.choice(alphabet) for _ in range(7))
        if not User.query.filter_by(referral_code=code).first():
            return code


@app.route("/")
def home():
    return render_template("index.html")



@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        referral_code = request.args.get("ref", "").strip().upper()
        return render_template(
            "register.html",
            message="",
            referral_code=referral_code
        )

    fullname = request.form.get("fullname", "").strip()
    email = request.form.get("email", "").strip().lower()
    phone = request.form.get("phone", "").strip()
    referral_code = request.form.get("referral_code", "").strip().upper()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not fullname or not email or not phone or not password:
        return render_template("register.html", message="Please complete all required fields.")
    if len(password) < 8:
        return render_template("register.html", message="Password must contain at least 8 characters.")
    if password != confirm_password:
        return render_template("register.html", message="Your passwords do not match.")
    if len(phone) < 7 or len(phone) > 30:
        return render_template("register.html", message="Please enter a valid phone number.")

    try:
        db.create_all()

        if User.query.filter_by(email=email).first():
            return render_template("register.html", message="An account with this email already exists.")
        if User.query.filter_by(phone=phone).first():
            return render_template("register.html", message="An account with this phone number already exists.")

        referred_by = None
        if referral_code:
            referrer = User.query.filter_by(referral_code=referral_code).first()
            if not referrer:
                return render_template("register.html", message="That referral code was not found.")
            referred_by = referrer.id

        hashed_password = generate_password_hash(password)

        user = User(
            name=fullname,
            username=make_username(fullname),
            fullname=fullname,
            email=email,
            phone=phone,
            password=hashed_password,
            password_hash=hashed_password,
            referral_code=make_referral_code(),
            referred_by=referred_by
        )
        db.session.add(user)
        db.session.commit()

        session["user_id"] = user.id
        session["user_name"] = user.fullname
        return redirect(url_for("dashboard"))

    except Exception:
        db.session.rollback()
        app.logger.exception("VIMATE registration failed")
        return render_template(
            "register.html",
            message="Registration could not be completed. Please check the database connection and try again."
        ), 503

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", message="")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not email or not password:
        return render_template(
            "login.html",
            message="Please enter your email and password."
        )

    user = User.query.filter_by(email=email).first()

    if not user:
        return render_template(
            "login.html",
            message="Invalid email or password."
        )

    stored_password = user.password_hash or user.password or ""

    try:
        valid = check_password_hash(stored_password, password)
    except (ValueError, TypeError):
        valid = False

    if not valid:
        return render_template(
            "login.html",
            message="Invalid email or password."
        )

    session.clear()
    session["user_id"] = user.id
    session["user_name"] = user.fullname or user.name

    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    ensure_investment_schema()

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
    )


@app.route("/plans")
def plans():
    plan_data = [
        ("VIP 2", 7000, 3000, 9000, 3, 2),
        ("VIP 3", 10000, 3000, 15000, 5, 3),
        ("VIP 4", 15000, 3214.29, 22500, 7, 3),
        ("VIP 5", 20000, 4285.71, 30000, 7, 3),
        ("VIP 6", 30000, 6428.57, 45000, 7, 3),
        ("VIP 7", 40000, 8571.43, 60000, 7, 3),
        ("VIP 8", 50000, 10714.29, 75000, 7, 3),
        ("VIP 9", 75000, 16071.43, 112500, 7, 3),
        ("VIP 10", 100000, 21428.57, 150000, 7, 3),
        ("VIP 11", 150000, 32142.86, 225000, 7, 3),
        ("VIP 12", 200000, 42857.14, 300000, 7, 3),
        ("VIP 13", 300000, 64285.71, 400000, 7, 3),
        ("VIP 14", 400000, 85714.29, 600000, 7, 3),
        ("VIP 15", 500000, 107142.86, 750000, 7, 3),
    ]

    plans = [
        dict(name=n, price=price, daily=daily,
             total=total, days=days, limit=limit)
        for n, price, daily, total, days, limit in plan_data
    ]

    return render_template("plans.html", plans=plans)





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
    """Create missing investment tables and safely add accounting fields."""
    statements = [
        """
        CREATE TABLE IF NOT EXISTS public.investments (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES public.users(id),
            plan TEXT NOT NULL,
            amount NUMERIC(14,2) NOT NULL,
            status TEXT DEFAULT 'ACTIVE',
            created_at TIMESTAMP DEFAULT NOW(),
            daily_return NUMERIC(12,2) NOT NULL DEFAULT 0,
            total_return NUMERIC(14,2) NOT NULL DEFAULT 0,
            duration_days INTEGER NOT NULL DEFAULT 0,
            claimed_total NUMERIC(14,2) NOT NULL DEFAULT 0,
            last_claim_date DATE,
            last_claim_at TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS public.reward_claim (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES public.users(id),
            investment_id INTEGER NOT NULL REFERENCES public.investments(id),
            amount NUMERIC(12,2) NOT NULL,
            status VARCHAR(20) NOT NULL,
            created_at TIMESTAMP DEFAULT NOW(),
            claim_date DATE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS public.referral_commissions (
            id BIGSERIAL PRIMARY KEY,
            referred_user_id BIGINT NOT NULL,
            referrer_id BIGINT NOT NULL,
            plan_name TEXT NOT NULL,
            activation_fee BIGINT NOT NULL,
            commission_amount BIGINT NOT NULL,
            created_at TIMESTAMP DEFAULT NOW(),
            investment_id INTEGER
        )
        """,
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS balance BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS withdrawal_balance NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS daily_return NUMERIC(12,2) NOT NULL DEFAULT 0",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS total_return NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS duration_days INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS claimed_total NUMERIC(14,2) NOT NULL DEFAULT 0",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS last_claim_date DATE",
        "ALTER TABLE public.investments ADD COLUMN IF NOT EXISTS last_claim_at TIMESTAMP",
        "ALTER TABLE public.reward_claim ADD COLUMN IF NOT EXISTS claim_date DATE",
        "ALTER TABLE public.referral_commissions ADD COLUMN IF NOT EXISTS investment_id INTEGER",
        "ALTER TABLE public.referral_commissions DROP CONSTRAINT IF EXISTS referral_commissions_referred_user_id_key",
        """CREATE UNIQUE INDEX IF NOT EXISTS referral_commissions_one_per_investment
           ON public.referral_commissions (investment_id)
           WHERE investment_id IS NOT NULL""",
        """CREATE UNIQUE INDEX IF NOT EXISTS reward_claim_one_per_day
           ON public.reward_claim (investment_id, claim_date)
           WHERE claim_date IS NOT NULL"""
    ]

    try:
        for statement in statements:
            db.session.execute(text(statement))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise



@app.route("/referrals")
def referrals():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    try:
        user = db.session.execute(
            text("SELECT referral_code FROM users WHERE id=:uid"),
            {"uid": user_id}
        ).mappings().first()

        if not user:
            session.clear()
            return redirect(url_for("login"))

        total = db.session.execute(
            text("""
                SELECT COUNT(*) AS total
                FROM users WHERE referred_by=:uid
            """),
            {"uid": user_id}
        ).mappings().first()["total"]

        earnings = db.session.execute(
            text("""
                SELECT COALESCE(SUM(commission_amount), 0) AS earned
                FROM public.referral_commissions
                WHERE referrer_id=:uid
            """),
            {"uid": user_id}
        ).mappings().first()["earned"]

        history = db.session.execute(
            text("""
                SELECT u.username, c.commission_amount, c.created_at
                FROM public.referral_commissions c
                JOIN users u ON u.id=c.referred_user_id
                WHERE c.referrer_id=:uid
                ORDER BY c.created_at DESC
                LIMIT 50
            """),
            {"uid": user_id}
        ).mappings().all()

        referral_link = (
            request.url_root.rstrip("/")
            + url_for("register", ref=user["referral_code"])
        )

        return render_template(
            "referrals.html",
            referral_code=user["referral_code"],
            referral_link=referral_link,
            total_referrals=total,
            total_earned=earnings,
            history=history
        )
    except Exception:
        db.session.rollback()
        app.logger.exception("Referral page failed")
        return "Could not load referrals. Please try again.", 503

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
            return render_template(
                "insufficient_balance.html",
                plan_name=plan_name,
                price=price,
                current_balance=current_balance,
                shortfall=Decimal(price) - current_balance
            ), 400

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

        new_investment = db.session.execute(
            text("""
                INSERT INTO investments
                    (user_id, plan, amount, status, created_at,
                     daily_return, total_return, duration_days, claimed_total)
                VALUES
                    (:uid, :plan, :amount, 'ACTIVE', NOW(),
                     :daily, :total, :days, 0)
                RETURNING id
            """),
            {
                "uid": user_id,
                "plan": plan_name,
                "amount": price,
                "daily": daily,
                "total": total,
                "days": days
            }
        ).mappings().first()

        investment_id = new_investment["id"]

        # Pay the inviter 10% only after a successful investment activation.
        referral = db.session.execute(
            text("SELECT referred_by FROM users WHERE id=:uid"),
            {"uid": user_id}
        ).mappings().first()

        if referral and referral["referred_by"]:
            referrer_id = referral["referred_by"]
            commission = (
                Decimal(str(price)) * Decimal("0.10")
            ).quantize(Decimal("0.01"))

            reward = db.session.execute(
                text("""
                    INSERT INTO public.referral_commissions
                        (investment_id, referrer_id, referred_user_id,
                         plan_name, activation_fee, commission_amount, created_at)
                    VALUES
                        (:iid, :rid, :uid, :plan, :price, :amount, NOW())
                    ON CONFLICT (investment_id) DO NOTHING
                    RETURNING id
                """),
                {
                    "iid": investment_id,
                    "rid": referrer_id,
                    "uid": user_id,
                    "plan": plan_name,
                    "price": int(price),
                    "amount": int(commission)
                }
            ).first()

            if reward:
                db.session.execute(
                    text("""
                        UPDATE users
                        SET withdrawal_balance =
                            COALESCE(withdrawal_balance, 0) + :amount
                        WHERE id=:rid
                    """),
                    {"amount": commission, "rid": referrer_id}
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
                       last_claim_date, last_claim_at,
                       (COALESCE(last_claim_at, created_at) <= NOW() - INTERVAL '24 hours') AS can_claim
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
                       claimed_total, status, created_at, last_claim_date,
                       last_claim_at,
                       (COALESCE(last_claim_at, created_at) <= NOW() - INTERVAL '24 hours') AS can_claim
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
        if not investment["can_claim"]:
            db.session.rollback()
            return "Your next claim will be available 24 hours after your previous claim.", 400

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
                    last_claim_at=NOW(),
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



@app.route("/withdraw", methods=["GET", "POST"])
def withdraw():
    message = ""
    minimum = 2000

    if request.method == "POST":
        try:
            amount = float(request.form.get("amount", "0"))
            if amount < minimum:
                message = "Minimum withdrawal is ₦2,000."
            else:
                session["withdrawal_amount"] = amount
                return __import__("flask").redirect("/withdraw/details")
        except ValueError:
            message = "Please enter a valid withdrawal amount."

    return render_template(
        "withdraw.html",
        minimum=minimum,
        message=message
    )




@app.route("/withdraw/details", methods=["GET", "POST"])
def withdraw_details():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    amount = session.get("withdrawal_amount")
    if not amount:
        return redirect(url_for("withdraw"))

    message = ""

    if request.method == "POST":
        bank_name = request.form.get("bank_name", "").strip()
        account_number = request.form.get("account_number", "").strip()
        account_name = request.form.get("account_name", "").strip()

        if not bank_name or not account_name or not account_number.isdigit() or len(account_number) != 10:
            return render_template("withdraw_details.html", amount=amount,
                                   message="Please enter valid bank details."), 400

        try:
            from decimal import Decimal
            import uuid

            requested = Decimal(str(amount)).quantize(Decimal("0.01"))

            if requested <= 0:
                return "Invalid withdrawal amount.", 400

            member = db.session.execute(
                text("""
                    SELECT withdrawal_balance
                    FROM users
                    WHERE id=:uid
                    FOR UPDATE
                """),
                {"uid": user_id}
            ).mappings().first()

            if not member:
                db.session.rollback()
                return redirect(url_for("login"))

            available = Decimal(str(member["withdrawal_balance"] or 0))

            if available < requested:
                db.session.rollback()
                return render_template(
                    "withdraw_details.html",
                    amount=amount,
                    message=f"Insufficient withdrawal balance. Available: ₦{available:,.2f}"
                ), 400

            tracking_id = str(uuid.uuid4())

            debit = db.session.execute(
                text("""
                    UPDATE users
                    SET withdrawal_balance = withdrawal_balance - :amount
                    WHERE id=:uid AND withdrawal_balance >= :amount
                    RETURNING id
                """),
                {"amount": requested, "uid": user_id}
            ).first()

            if not debit:
                db.session.rollback()
                return render_template(
                    "withdraw_details.html",
                    amount=amount,
                    message="Insufficient withdrawal balance. Please try again."
                ), 400

            withdrawal = WithdrawalRequest(
                user_id=user_id,
                session_id=tracking_id,
                amount=requested,
                bank_name=bank_name,
                account_number=account_number,
                account_name=account_name,
                status="PENDING"
            )
            db.session.add(withdrawal)
            db.session.commit()

            session.pop("withdrawal_amount", None)
            return redirect(url_for("transactions"))

        except Exception:
            db.session.rollback()
            app.logger.exception("Could not save withdrawal request")
            return "Could not save withdrawal request. Please try again.", 503

    return render_template("withdraw_details.html", amount=amount, message=message)


class DepositRequest(db.Model):
    __tablename__ = "deposit_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    session_id = db.Column(db.String(64), nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    sender_name = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="PENDING")
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())



class WithdrawalRequest(db.Model):
    __tablename__ = "withdrawal_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    session_id = db.Column(db.String(64), nullable=False, index=True)
    amount = db.Column(db.Integer, nullable=False)
    bank_name = db.Column(db.String(120), nullable=False)
    account_number = db.Column(db.String(10), nullable=False)
    account_name = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="PENDING")
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())


@app.route("/deposit", methods=["GET", "POST"])
def deposit():
    minimum = 7000
    message = ""

    current_user = db.session.get(User, session.get("user_id"))
    if not current_user:
        return redirect(url_for("login"))

    if request.method == "POST":
        step = request.form.get("step", "")

        if step == "amount":
            try:
                amount = float(request.form.get("amount", "0"))
                if amount < minimum:
                    message = "Minimum deposit is ₦7,000."
                elif amount > 100000000:
                    message = "Please enter a valid deposit amount."
                else:
                    session["deposit_amount"] = round(amount, 2)
                    return render_template(
                        "deposit.html", step=2, amount=round(amount, 2),
                        minimum=minimum, message=""
                    )
            except (TypeError, ValueError):
                message = "Please enter a valid deposit amount."

        elif step == "confirm":
            sender_name = request.form.get("sender_name", "").strip()
            amount = session.get("deposit_amount")

            if not amount:
                return redirect(url_for("deposit"))
            if len(sender_name) < 2 or len(sender_name) > 120:
                message = "Enter the name used to make the bank transfer."
                return render_template(
                    "deposit.html", step=2, amount=amount,
                    minimum=minimum, message=message
                )

            try:
                # Create the table when the first request is submitted.
                db.create_all()
                import uuid
                tracking_id = session.get("deposit_session_id")
                if not tracking_id:
                    tracking_id = str(uuid.uuid4())
                    session["deposit_session_id"] = tracking_id

                payment = DepositRequest(
                    user_id=current_user.id,
                    session_id=tracking_id,
                    amount=amount,
                    sender_name=sender_name,
                    status="PENDING"
                )
                db.session.add(payment)
                db.session.commit()
                session.pop("deposit_amount", None)
                return render_template(
                    "deposit.html", step=3, amount=amount,
                    minimum=minimum, message="",
                    request_id=payment.id
                )
            except Exception:
                db.session.rollback()
                app.logger.exception("Could not save deposit request")
                message = "We could not save your request. Please try again later."
                return render_template(
                    "deposit.html", step=2, amount=amount,
                    minimum=minimum, message=message
                )

    return render_template(
        "deposit.html", step=1, amount=None,
        minimum=minimum, message=message
    )




@app.route("/transactions")
def transactions():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    history = []

    try:
        payments = DepositRequest.query.filter_by(
            user_id=user_id
        ).order_by(DepositRequest.created_at.desc()).all()

        for payment in payments:
            history.append({
                "type": "Deposit",
                "status": payment.status,
                "amount": payment.amount,
                "reference": f"DEP-{payment.id}",
                "details": f"Sender: {payment.sender_name}",
                "date": payment.created_at
            })
    except Exception:
        app.logger.exception("Could not load transaction history")

    return render_template("transactions.html", history=history)



def admin_required():
    return session.get("vimate_admin") is True


@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if admin_required():
        return redirect(url_for("admin_dashboard"))

    message = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        admin_email = os.getenv("VIMATE_ADMIN_EMAIL", "").strip().lower()
        admin_password = os.getenv("VIMATE_ADMIN_PASSWORD", "")

        if (admin_email and admin_password
                and secrets.compare_digest(email, admin_email)
                and secrets.compare_digest(password, admin_password)):
            session.clear()
            session["vimate_admin"] = True
            return redirect(url_for("admin_dashboard"))

        message = "Invalid admin email or password."

    return render_template("admin_login.html", message=message)


@app.route("/admin/dashboard")
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("admin_login"))

    db.create_all()

    users = db.session.execute(text("""
        SELECT id, name, username, email, balance, created_at
        FROM users ORDER BY id DESC
    """)).mappings().all()

    deposits = DepositRequest.query.order_by(
        DepositRequest.created_at.desc()
    ).all()

    withdrawals = WithdrawalRequest.query.order_by(
        WithdrawalRequest.created_at.desc()
    ).all()

    total_balance = sum(int(u["balance"] or 0) for u in users)

    return render_template(
        "admin_dashboard.html",
        users=users,
        deposits=deposits,
        withdrawals=withdrawals,
        total_users=len(users),
        total_balance=total_balance,
        pending_deposits=sum(1 for x in deposits if x.status == "PENDING"),
        pending_withdrawals=sum(1 for x in withdrawals if x.status == "PENDING")
    )


@app.route("/admin/request/<string:kind>/<int:request_id>/<string:action>", methods=["POST"])
def admin_update_request(kind, request_id, action):
    if not admin_required():
        return redirect(url_for("admin_login"))

    if action not in ("approve", "reject"):
        return "Invalid action.", 400

    model = DepositRequest if kind == "deposit" else (
        WithdrawalRequest if kind == "withdrawal" else None
    )
    if model is None:
        return "Invalid request type.", 400

    item = db.session.execute(
        db.select(model)
        .where(model.id == request_id)
        .with_for_update()
    ).scalar_one_or_none()

    if item is None:
        return "Request not found.", 404

    if item.status != "PENDING":
        return redirect(url_for("admin_dashboard"))

    if action == "approve":
        if kind == "deposit":
            result = db.session.execute(
                text("""
                    UPDATE users
                    SET balance = COALESCE(balance, 0) + :amount
                    WHERE id = :user_id
                """),
                {
                    "amount": item.amount,
                    "user_id": item.user_id
                }
            )

            if result.rowcount != 1:
                db.session.rollback()
                return "Member account not found. Deposit was not approved.", 404

        item.status = "APPROVED"
    else:
        if kind == "withdrawal":
            refund = db.session.execute(
                text("""
                    UPDATE users
                    SET withdrawal_balance =
                        COALESCE(withdrawal_balance, 0) + :amount
                    WHERE id=:uid
                    RETURNING id
                """),
                {"amount": item.amount, "uid": item.user_id}
            ).first()

            if not refund:
                db.session.rollback()
                return "Member account not found. Withdrawal was not rejected.", 404

        item.status = "REJECTED"

    db.session.commit()
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/logout")
def admin_logout():
    session.pop("vimate_admin", None)
    return redirect(url_for("admin_login"))


@app.route("/welcome")
def welcome():
    return render_template("welcome.html")

@app.route("/health")
def health():
    return {"status": "VIMATE is running", "database": "configured"}

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
