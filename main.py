import asyncio
import getpass
from telethon import TelegramClient
from telethon.errors import (
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession
from telethon.tl.functions.auth import ResendCodeRequest
import config
from plugins import (
    timer_saver,
    quote,
    media_saver,
    auto_reply,
    sticker_packs,
    cloner,
    media_to_sticker,
    ai_assistant,
    hack,
    user_info,
    admin,
)


async def login_with_otp(client: TelegramClient):
    phone = input("Enter phone number with country code (e.g. +91XXXXXXXXXX): ").strip()
    sent = await client.send_code_request(phone)
    print(f"OTP sent via: {sent.type.__class__.__name__}")
    print("Type 'r' and press Enter to resend the OTP if you do not receive it.")

    while True:
        code = input("Enter the OTP code: ").strip()
        if code.lower() == "r":
            try:
                sent = await client(ResendCodeRequest(phone, sent.phone_code_hash))
                print(f"OTP resent via: {sent.type.__class__.__name__}")
            except Exception as e:
                print(f"Could not resend OTP: {e}")
            continue

        try:
            await client.sign_in(
                phone=phone,
                code=code,
                phone_code_hash=sent.phone_code_hash,
            )
            break
        except (PhoneCodeInvalidError, PhoneCodeExpiredError):
            print("Code invalid or expired. Try again or type 'r' to resend.")
        except SessionPasswordNeededError:
            password = getpass.getpass("Enter your Telegram 2FA password: ")
            await client.sign_in(password=password)
            break


async def main():
    if not config.API_ID or not config.API_HASH:
        raise RuntimeError("Missing API_ID or API_HASH environment variables.")

    session = (
        StringSession(config.STRING_SESSION)
        if config.STRING_SESSION
        else config.SESSION_NAME
    )

    client = TelegramClient(
        session,
        config.API_ID,
        config.API_HASH,
        connection_retries=None,
        retry_delay=2,
        auto_reconnect=True,
    )

    timer_saver.register(client)
    quote.register(client)
    media_saver.register(client)
    auto_reply.register(client)
    sticker_packs.register(client)
    cloner.register(client)
    media_to_sticker.register(client)
    ai_assistant.register(client)
    hack.register(client)
    user_info.register(client)
    admin.register(client)

    await client.connect()

    if not await client.is_user_authorized():
        if config.STRING_SESSION:
            raise RuntimeError("STRING_SESSION is invalid or expired. Generate a new one.")
        await login_with_otp(client)

    me = await client.get_me()
    print(f"Logged in as {me.first_name} | All 11 plugins active.")
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())