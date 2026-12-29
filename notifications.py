"""Local notification settings. Secrets are stored by the OS credential manager."""
import asyncio
import getpass
import json
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

import httpx
import keyring

SERVICE="Vector NonKYC"


def deliver(channel,text):
    if channel=="windows":
        from windows_toasts import Toast, WindowsToaster
        toast=Toast()
        toast.text_fields=["Vector • Paper",text]
        WindowsToaster("Vector").show_toast(toast)
    elif channel=="discord":
        url=keyring.get_password(SERVICE,channel)
        if not url or not re.fullmatch(r"https://discord\.com/api/webhooks/[0-9]+/[\w.-]+",url):
            raise ValueError("Configure Discord")
        httpx.post(url,json={"content":"Vector • "+text,"allowed_mentions":{"parse":[]}},timeout=8).raise_for_status()
    elif channel=="email":
        cfg=json.loads(keyring.get_password(SERVICE,channel) or "{}")
        m=EmailMessage()
        m["Subject"]="Vector paper trading alert"
        m["From"]=cfg["sender"]
        m["To"]=cfg["recipient"]
        m.set_content(text)
        with smtplib.SMTP_SSL(cfg["server"],465,timeout=10,context=ssl.create_default_context()) as smtp:
            smtp.login(cfg["user"],cfg["password"])
            smtp.send_message(m)


async def worker(engine):
    db=engine.db
    while True:
        await asyncio.sleep(1)
        row=db.execute("SELECT id,channel,message,attempts FROM alerts WHERE due<=? ORDER BY id LIMIT 1",(time.time(),)).fetchone()
        if not row:
            continue
        uid,channel,msg,attempts=row
        try:
            if engine.s["alerts"][channel]:
                await asyncio.to_thread(deliver,channel,msg)
        except Exception:
            if attempts<2:
                db.execute("UPDATE alerts SET attempts=attempts+1,due=? WHERE id=?",(time.time()+30*(attempts+1),uid))
                engine.save()
                continue
            engine.log("Alert delivery failed • "+channel,False)
        db.execute("DELETE FROM alerts WHERE id=?",(uid,))
        engine.save()


if __name__=="__main__":
    choice=input("Channel to configure (discord/email): ").strip()
    if choice=="discord":
        keyring.set_password(SERVICE,choice,getpass.getpass("Discord webhook URL: ").strip())
    elif choice=="email":
        config={k:input(k+": ").strip() for k in ("server","sender","recipient","user")}
        config["password"]=getpass.getpass("SMTP app password (TLS port 465): ")
        keyring.set_password(SERVICE,choice,json.dumps(config))
