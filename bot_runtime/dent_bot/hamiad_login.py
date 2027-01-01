"""Owner-only Moodle CAPTCHA handoff. The website remains sole session owner."""
from __future__ import annotations

import logging

from .api import BotApiError
from .navid import decode_captcha_data_uri
from .persian_datetime import format_jalali_datetime


def hamiad_captcha_caption(expires_at: str) -> str:
    rendered = format_jalali_datetime(expires_at)
    expiry = f"\nاعتبار تصویر: <b>{rendered}</b>" if rendered else ""
    return (
        "<b>🎓 ورود به همیاد</b>\n\n"
        "کد داخل تصویر را با <b>پاسخ به همین پیام</b> بفرست. "
        "نام کاربری و رمزت از قبل در سایت ذخیره است."
        f"{expiry}\n\n"
        "برای تصویر تازه /hamiad را بفرست."
    )



def enlarge_hamiad_captcha(image: bytes) -> bytes:
    """Make Moodle's ۱۳۰×۴۰ CAPTCHA readable in Telegram's photo viewer.

    Pillow is optional: return the original bytes if a platform runtime lacks it.
    Never alter the CAPTCHA value, session or transport reference.
    """
    try:
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(image)) as source:
            source.load()
            if source.format != "PNG" or source.width > 500 or source.height > 200:
                return image
            result = source.convert("RGB").resize(
                (source.width * 5, source.height * 5),
                resample=Image.Resampling.NEAREST,
            )
            output = BytesIO()
            result.save(output, format="PNG")
            return output.getvalue()
    except (ImportError, OSError, ValueError):
        return image


def send_hamiad_login_challenge(*, api, state, site_api, owner_id: int) -> dict:
    result = site_api.hamiad_login_start(owner_id)
    status = str(result.get("status") or "")
    if status == "connected":
        state.clear_hamiad_challenge()
        return result
    if status != "challenge":
        raise BotApiError("تصویر ورود همیاد در دسترس نیست.")
    image = enlarge_hamiad_captcha(decode_captcha_data_uri(result.get("captchaDataUri")))
    challenge_ref = str(result.get("challengeRef") or "")
    expires_at = str(result.get("expiresAt") or "")
    if len(challenge_ref) != 32 or not expires_at:
        raise BotApiError("شناسه تصویر همیاد معتبر نیست.")
    sent = api.send_photo_bytes(
        owner_id, image,
        caption=hamiad_captcha_caption(expires_at),
        reply_markup={
            "force_reply": True,
            "selective": True,
            "input_field_placeholder": "کد داخل تصویر",
        },
        filename="hamiad-captcha.png",
    )
    message_id = int(sent.get("message_id") or 0)
    if message_id <= 0:
        raise BotApiError("شناسه پیام تصویر همیاد دریافت نشد.")
    state.set_hamiad_challenge(challenge_ref, message_id, expires_at)
    return result


def is_hamiad_captcha_reply(app, message: dict) -> bool:
    """A reply to the picture, or just the code while the picture is waiting."""
    from .student_assistant import challenge_expired, clean_captcha_answer

    pending = app.state.hamiad_challenge()
    if not pending:
        return False
    reply = dict(message.get("reply_to_message") or {})
    if reply:
        return int(reply.get("message_id") or 0) == int(pending["message_id"])
    return (
        bool(clean_captcha_answer(str(message.get("text") or "")))
        and not challenge_expired(str(pending["expires_at"]))
        and app.state.dialog(app.owner_id) is None
    )


def _painter(app, chat_id: int):
    """One message that starts as "wait" and ends as the result."""
    message = {"id": 0}

    def paint(text, markup) -> None:
        if message["id"]:
            try:
                app.api.edit(chat_id, message["id"], text, markup)
                return
            except BotApiError:
                message["id"] = 0
        message["id"] = int(dict(app.api.send(chat_id, text, markup) or {}).get("message_id") or 0)

    return paint


def _home_keyboard():
    from .ui import button, keyboard

    return keyboard([button("↩️ مرکز همیاد", action="hamiad-center"), button("🏠 خانه", action="home")])


def _retry_keyboard(app):
    from .ui import button, keyboard

    return keyboard(
        [button("🔐 تصویر جدید همیاد", action="hamiad:login", style="primary")],
        [button("🌐 همیاد در سایت", url=app.site_url.rstrip("/") + "/hamiad/")],
        [button("↩️ مرکز همیاد", action="hamiad-center"), button("🏠 خانه", action="home")],
    )


def start_hamiad_login(app, chat_id: int) -> None:
    """The university takes from one second to a minute, so a thread waits for it."""
    from .hamiad_center import hamiad_center, open_hamiad
    from .message_frames import frame_error
    from .site_api import SiteApiError

    if app.site_api is None:
        app.api.send(chat_id, frame_error("ارتباط با همیاد برقرار نیست."), _home_keyboard())
        return
    center = hamiad_center(app)
    if not center.begin_login():
        app.api.send(chat_id, "⏳ ورود به همیاد در حال انجام است؛ نتیجه همین‌جا می‌آید.", _home_keyboard())
        return

    paint = _painter(app, chat_id)

    def work() -> None:
        try:
            result = send_hamiad_login_challenge(
                api=app.api, state=app.state, site_api=app.site_api, owner_id=app.owner_id,
            )
            if result.get("status") == "connected":
                open_hamiad(
                    app, "hamiad:refresh:center",
                    show=lambda screen: paint(screen.text, screen.keyboard), is_current=lambda: True,
                )
            else:
                paint("🔐 تصویر ورود را فرستادم. کد داخلش را بفرست.", _home_keyboard())
        except (SiteApiError, BotApiError) as error:
            paint(frame_error(str(error)), _retry_keyboard(app))
        except Exception:
            logging.exception("hamiad login start failed")
            paint(frame_error("تصویر ورود همیاد آماده نشد."), _retry_keyboard(app))
        finally:
            center.end_login()

    try:
        paint("⏳ در حال وصل شدن به همیاد…", _home_keyboard())
    except BaseException:
        center.end_login()
        raise
    center.spawn(work)


def complete_hamiad_captcha(app, chat_id: int, text: str, message: dict) -> None:
    from .hamiad_center import hamiad_center
    from .message_frames import frame_error
    from .site_api import SiteApiError
    from .student_assistant import challenge_expired, clean_captcha_answer
    from .ui import button, keyboard

    pending = app.state.hamiad_challenge()
    if not pending or not is_hamiad_captcha_reply(app, message):
        return
    code = clean_captcha_answer(text)
    if not code or len(code) > 10:
        app.api.send(
            chat_id,
            frame_error("کد تصویر باید بین ۴ تا ۱۰ حرف یا عدد باشد؛ دوباره بفرستش."),
            _retry_keyboard(app),
        )
        return
    if challenge_expired(str(pending["expires_at"])):
        app.state.clear_hamiad_challenge()
        app.api.send(chat_id, frame_error("مهلت این تصویر تمام شده است."), _retry_keyboard(app))
        return
    if app.site_api is None:
        return
    consumed = app.state.take_hamiad_challenge(message_id=int(pending["message_id"]))
    if not consumed:
        return
    paint = _painter(app, chat_id)

    def work() -> None:
        try:
            result = app.site_api.hamiad_login_complete(
                app.owner_id,
                challenge_ref=str(consumed["challenge_ref"]),
                captcha_code=code.upper(),
            )
            if result.get("status") != "connected":
                raise SiteApiError("ورود به همیاد تأیید نشد.")
            paint(
                "<b>✅ ورود به همیاد تأیید شد</b>\n\nحالا درس‌ها و تکلیف‌ها را می‌توانی ببینی.",
                keyboard(
                    [button("📚 دیدن همیاد", action="hamiad:refresh:center", style="primary")],
                    [button("🏠 خانه", action="home")],
                ),
            )
        except SiteApiError as error:
            paint(frame_error(str(error) + " برای ورود دوباره تصویر تازه بگیر."), _retry_keyboard(app))
        except Exception:
            logging.exception("hamiad login failed")
            paint(frame_error("ورود به همیاد انجام نشد. تصویر تازه بگیر."), _retry_keyboard(app))

    paint("⏳ در حال ورود به همیاد…", _home_keyboard())
    hamiad_center(app).spawn(work)
