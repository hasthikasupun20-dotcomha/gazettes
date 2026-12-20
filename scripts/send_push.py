#!/usr/bin/env python3
"""Send push notifications for new notices and closing-tomorrow reminders.

Runs after fetch_notices.py / add_closing.py in the hourly workflow.
Needs the FIREBASE_SERVICE_ACCOUNT secret (the service-account JSON). Without it
the script just skips, so the rest of the workflow keeps working.
State lives in pushed.json so nothing is sent twice.
"""
import json, os, sys
from datetime import datetime, timedelta, timezone

SITE = "https://hasthikasupun20-dotcomha.github.io/gazettes/"
NOTICES = "notices.json"
STATE = "pushed.json"
CAT = {"g": "Government Jobs", "c": "Courses", "p": "Private Jobs"}
MAX_SINGLE = 3  # more new notices than this -> one summary message instead


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def plan_messages(tokens, new, soon):
    """tokens: [(token, prefs dict)]. Returns [(token, title, body)]."""
    out = []
    for tok, v in tokens:
        mine = [n for n in new if v.get(n.get("cat"))]
        if len(mine) > MAX_SINGLE:
            cats = ", ".join(CAT[c] for c in CAT if any(n["cat"] == c for n in mine))
            out.append((tok, f"{len(mine)} new notices", cats))
        else:
            for n in mine:
                out.append((tok, f"{CAT[n['cat']]}: {(n.get('title') or '')[:80]}", n.get("org") or ""))
        if v.get("d"):
            for n in soon:
                out.append((tok, f"Closing tomorrow: {(n.get('title') or '')[:70]}", n.get("org") or ""))
    return out


def send_all(db, messaging, plan):
    """Send [(token, title, body)]; delete tokens FCM says are gone. Returns (sent, failed, removed)."""
    sent = failed = removed = 0
    for i in range(0, len(plan), 500):
        chunk = plan[i:i + 500]
        msgs = [
            messaging.Message(
                token=tok,
                notification=messaging.Notification(title=title, body=body),
                webpush=messaging.WebpushConfig(fcm_options=messaging.WebpushFCMOptions(link=SITE)),
            )
            for tok, title, body in chunk
        ]
        resp = messaging.send_each(msgs)
        for (tok, _, _), r in zip(chunk, resp.responses):
            if r.success:
                sent += 1
            else:
                failed += 1
                if isinstance(r.exception, (messaging.UnregisteredError, messaging.SenderIdMismatchError)):
                    db.collection("tokens").document(tok).delete()
                    removed += 1
                else:
                    print("push: send error:", r.exception)
    return sent, failed, removed


def main():
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    if not raw:
        print("push: no FIREBASE_SERVICE_ACCOUNT secret - skipping")
        return
    if os.environ.get("TEST_PUSH", "").lower() == "true":
        import firebase_admin
        from firebase_admin import credentials, firestore, messaging
        firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)))
        db = firestore.client()
        tokens = [d.id for d in db.collection("tokens").stream()]
        plan = [(t, "Gazettes test", "Notifications are working on this device.") for t in tokens]
        sent, failed, removed = send_all(db, messaging, plan)
        print(f"push: TEST devices={len(tokens)} sent={sent} failed={failed} removed={removed}")
        return
    data = load(NOTICES, {})
    notices = [n for n in data.get("notices", []) if n.get("cat") in CAT and n.get("url")]
    urls = {n["url"] for n in notices}
    state = load(STATE, None)
    if state is None:
        save(STATE, {"seen": sorted(urls), "dl": []})
        print(f"push: first run - marked {len(urls)} notices as already seen, nothing sent")
        return
    seen = set(state.get("seen", []))
    dl = set(state.get("dl", []))
    new = [n for n in notices if n["url"] not in seen]
    tomorrow = (datetime.now(timezone(timedelta(hours=5, minutes=30))).date() + timedelta(days=1)).isoformat()
    soon = [n for n in notices if n.get("closing") == tomorrow and n["url"] not in dl]
    if not new and not soon:
        print("push: nothing to send")
        return

    import firebase_admin
    from firebase_admin import credentials, firestore, messaging
    firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)))
    db = firestore.client()
    tokens = [(d.id, d.to_dict() or {}) for d in db.collection("tokens").stream()]
    plan = plan_messages(tokens, new, soon)

    sent, failed, removed = send_all(db, messaging, plan)

    save(STATE, {"seen": sorted(urls), "dl": sorted((dl & urls) | {n["url"] for n in soon})})
    print(f"push: devices={len(tokens)} new={len(new)} closing_tomorrow={len(soon)} sent={sent} failed={failed} removed={removed}")


if __name__ == "__main__":
    main()
