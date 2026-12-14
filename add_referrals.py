from pathlib import Path

p = Path("app.py")
s = p.read_text()

# 1. Add a permanent commission ledger.
needle = '        "ALTER TABLE users ADD COLUMN IF NOT EXISTS withdrawal_balance NUMERIC(14,2) NOT NULL DEFAULT 0",'
replacement = needle + '''
        """CREATE TABLE IF NOT EXISTS referral_commissions (
            id BIGSERIAL PRIMARY KEY,
            referrer_id INTEGER NOT NULL REFERENCES users(id),
            referred_user_id INTEGER NOT NULL REFERENCES users(id),
            investment_id INTEGER NOT NULL UNIQUE REFERENCES investments(id),
            amount NUMERIC(14,2) NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )""",'''
assert needle in s, "Could not find investment schema insertion point."
s = s.replace(needle, replacement, 1)

# 2. Automatically fill referral code from the referral link.
old = '''    if request.method == "GET":
        return render_template("register.html", message="")'''
new = '''    if request.method == "GET":
        referral_code = request.args.get("ref", "").strip().upper()
        return render_template(
            "register.html",
            message="",
            referral_code=referral_code
        )'''
assert old in s, "Could not find registration GET section."
s = s.replace(old, new, 1)

# 3. Make the registration template remember the referral code.
# This is handled in the template separately below.

# 4. Add the referral dashboard route.
route = '''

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
                SELECT COALESCE(SUM(amount), 0) AS earned
                FROM referral_commissions
                WHERE referrer_id=:uid
            """),
            {"uid": user_id}
        ).mappings().first()["earned"]

        history = db.session.execute(
            text("""
                SELECT u.username, c.amount, c.created_at
                FROM referral_commissions c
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

'''
marker = '@app.route("/activate-plan", methods=["POST"])'
assert marker in s, "Could not find activation route."
assert 'def referrals()' not in s
s = s.replace(marker, route + marker, 1)

# 5. Return the new investment ID when creating an investment.
old_insert = '''                VALUES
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

        db.session.commit()'''

new_insert = '''                VALUES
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
                    INSERT INTO referral_commissions
                        (referrer_id, referred_user_id, investment_id, amount)
                    VALUES
                        (:rid, :uid, :iid, :amount)
                    ON CONFLICT (investment_id) DO NOTHING
                    RETURNING id
                """),
                {
                    "rid": referrer_id,
                    "uid": user_id,
                    "iid": investment_id,
                    "amount": commission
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

        db.session.commit()'''

assert old_insert in s, "Could not match the existing investment INSERT. No activation changes made."
s = s.replace(old_insert, new_insert, 1)

p.write_text(s)
print("Referral backend changes applied.")
