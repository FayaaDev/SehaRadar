"""Native Telegram integration for the staged Seha approval plugin."""
from contextlib import suppress
import re

from .approvals import ApprovalError, ApprovalStore, CHAT_ID, consent_text, STATUS_RESERVE

FAILURE = "تعذّر تأكيد عرض أزرار الموافقة. استخدم /plans للتحقق من الحالة."


def register(ctx):
    """Register only the pattern-scoped native Telegram handlers."""
    if ctx.profile_name != "seha-bot":
        return
    from hermes_constants import get_hermes_home
    home = get_hermes_home().resolve()

    def factory(application, adapter):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        from telegram.ext import CallbackQueryHandler, CommandHandler
        store = ApprovalStore(home)

        def active():
            return ctx.profile_name == "seha-bot" and get_hermes_home().resolve() == home

        async def allowed(update, callback=False):
            message = getattr(update.callback_query, "message", None) if callback else getattr(update, "effective_message", None)
            actor = getattr(update.callback_query, "from_user", None) if callback else getattr(update, "effective_user", None)
            return bool(active() and message and getattr(getattr(message, "chat", None), "id", None) == CHAT_ID
                        and getattr(message, "sender_chat", None) is None and actor
                        and type(getattr(actor, "id", None)) is int and actor.id in (242367638, 7123797904)
                        and getattr(actor, "is_bot", None) is False)

        def keyboard(nonce, digest):
            labels = (("موافقة Dab", "approve_abdullah"), ("موافقة Fayaa", "approve_ahmad"),
                      ("طلب تعديل", "change"), ("رفض", "reject"))
            buttons = [InlineKeyboardButton(label, callback_data=f"seha_ap:{nonce}:{action}:{digest[:8]}")
                       for label, action in labels]
            if any(len(button.callback_data.encode()) > 64 for button in buttons):
                raise ApprovalError("callback too long")
            return InlineKeyboardMarkup([buttons[:2], buttons[2:]])

        def card(plan):
            status = f"\n\nالحالة: {plan['status']}"
            decisions = plan["decisions"]
            status += f"\nDab: {decisions['abdullah']}\nFayaa: {decisions['ahmad']}"
            missing = [name for name, key in (("Dab", "abdullah"), ("Fayaa", "ahmad"))
                       if decisions[key] != "approved"]
            status += "\nMissing approval: " + (", ".join(missing) or "none")
            if len(status.encode("utf-16-le")) // 2 > STATUS_RESERVE:
                raise ApprovalError("invalid status")
            return consent_text(plan) + status

        def verified(message, bot_id, text, message_id=None):
            """Require a Telegram Message receipt, not None/False/inline success."""
            sender = getattr(message, "from_user", None)
            identifier = getattr(message, "message_id", None)
            return (type(identifier) is int and identifier > 0
                    and (message_id is None or identifier == message_id)
                    and getattr(getattr(message, "chat", None), "id", None) == CHAT_ID
                    and sender is not None and sender.id == bot_id and sender.is_bot is True
                    and getattr(message, "text", None) == text)

        async def plans(update, context):
            if not await allowed(update):
                return
            rows = store.list_plans()
            text = "لا توجد خطط." if not rows else "\n".join(
                f"{row['plan_id']} v{row['version']}: {row['status']}" for row in rows)
            # Only the list splits. Consent cards retain the existing bounded, whole-card protocol.
            chunk, size = [], 0
            for char in text:
                width = len(char.encode('utf-16-le')) // 2
                if size + width > 4000:
                    await update.effective_message.reply_text(''.join(chunk), parse_mode='')
                    chunk, size = [], 0
                chunk.append(char)
                size += width
            if chunk:
                await update.effective_message.reply_text(''.join(chunk), parse_mode='')

        async def plan(update, context):
            if not await allowed(update):
                return
            args = getattr(context, "args", [])
            if len(args) != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args[0]):
                await update.effective_message.reply_text("الاستخدام: /plan PLAN_ID", parse_mode='')
                return
            item = store.get_plan(args[0])
            if not item:
                await update.effective_message.reply_text("الخطة غير متاحة للموافقة.", parse_mode='')
                return
            # The message is sent first; if it fails, no nonce/card state is created.
            try:
                text = card(item)
                sent = await update.effective_message.reply_text(text, parse_mode='')
                if not verified(sent, context.bot.id, text):
                    return
            except Exception:
                return
            if item["status"] in ("expired", "blocked"):
                return
            nonce = store.new_nonce()
            try:
                store.issue_card(item["plan_id"], item["version"], nonce, CHAT_ID, sent.message_id, context.bot.id)
                attached = await sent.edit_reply_markup(reply_markup=keyboard(nonce, item["digest"]))
                if not verified(attached, context.bot.id, text, sent.message_id):
                    raise ApprovalError("unverified delivery")
            except Exception:
                with suppress(Exception):
                    await update.effective_message.reply_text(FAILURE, parse_mode='')

        async def callback(update, context):
            query = update.callback_query
            if not await allowed(update, callback=True):
                with suppress(Exception):
                    await query.answer()
                return
            message, sender = query.message, getattr(query.message, "from_user", None)
            match = re.fullmatch(r"seha_ap:([0-9a-f]{12,32}):(approve_abdullah|approve_ahmad|change|reject):([0-9a-f]{8})",
                                 query.data if isinstance(query.data, str) else "")
            if not match or not sender or sender.id != context.bot.id or sender.is_bot is not True:
                with suppress(Exception):
                    await query.answer()
                return
            nonce, action, digest_prefix = match.groups()
            owners = {'approve_abdullah': (242367638, 'Dab'), 'approve_ahmad': (7123797904, 'Fayaa')}
            if action in owners and query.from_user.id != owners[action][0]:
                with suppress(Exception):
                    await query.answer(text=f"هذا زر {owners[action][1]} فقط. استخدم زر موافقتك؛ لم تُسجّل موافقة.", show_alert=True)
                return
            with suppress(Exception):
                await query.answer()
            try:
                # The store checks the full frozen digest, current version, nonce and callback replay intent.
                result = store.vote(nonce, action, query.from_user.id, query.id, CHAT_ID, message.message_id,
                                    context.bot.id, digest_prefix)
                item = store.get_plan(result["plan_id"], result["version"])
            except ApprovalError:
                return
            try:
                latest = store.result(result["plan_id"], result["version"])
                text = card(store.get_plan(latest["plan_id"], latest["version"]))
                edited = await query.edit_message_text(text, reply_markup=keyboard(nonce, item["digest"]), parse_mode='')
                if not verified(edited, context.bot.id, text, message.message_id):
                    raise ApprovalError("unverified delivery")
                await message.reply_text(f"تم حفظ الحالة: {latest['status']}.", parse_mode='')
            except Exception:
                # Never repeat the durable write when rendering/reading fails.
                with suppress(Exception):
                    await message.reply_text("حُفظ الطلب محليًا، لكن تعذّر تحديث البطاقة. استخدم /plans.", parse_mode='')

        application.add_handler(CommandHandler("plans", plans))
        application.add_handler(CommandHandler("plan", plan))
        application.add_handler(CallbackQueryHandler(callback, pattern=r"^seha_ap:"))
        if hasattr(application, 'bot_data'):
            application.bot_data['seha_plans'] = plans

    ctx.register_platform_handler("telegram", factory)
