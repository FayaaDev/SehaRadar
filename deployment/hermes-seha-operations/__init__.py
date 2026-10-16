"""Staged native Telegram integration. Never opens its own Telegram connection."""
COMMANDS = ('ops', 'tasks', 'waiting', 'addtask', 'taskupdate', 'expenses', 'expense',
            'confirmexpense', 'reimburse', 'report')


def register(ctx):
    if ctx.profile_name != 'seha-bot':
        return
    from hermes_constants import get_hermes_home
    home = get_hermes_home().resolve()
    database = home / 'state/seha-operations/operations.sqlite3'

    def factory(application, adapter):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        from telegram.ext import CommandHandler, CallbackQueryHandler
        from seha_ops.store import Store
        from seha_ops.telegram import Operations
        from seha_ops.reports import render_report, read_approval_lines
        operations = Operations(Store(database), InlineKeyboardButton, InlineKeyboardMarkup, database=database,
                                report_renderer=lambda store: render_report(store, approval_reader=lambda:
                                    read_approval_lines(home / 'state/approvals/approvals.sqlite3')),
                                route_resolver=lambda name: getattr(application, 'bot_data', {}).get('seha_' + name))

        def active():
            return ctx.profile_name == 'seha-bot' and get_hermes_home().resolve() == home

        for command in COMMANDS:
            async def invoke(update, context, name=command):
                if active():
                    await operations.command(name, update, context)
            application.add_handler(CommandHandler(command, invoke))

        async def callback(update, context):
            if active():
                await operations.callback(update, context)
        application.add_handler(CallbackQueryHandler(callback, pattern=r'^seha_ops:'))
        application.add_handler(CallbackQueryHandler(callback, pattern=r'^seha_money:'))

    ctx.register_platform_handler('telegram', factory)
