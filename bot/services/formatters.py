from html import escape

from bot.db.models import OrdersORM, RepliesORM, SettingsORM


def format_status_text(is_enabled: bool, settings_row: SettingsORM | None, session_is_valid: bool) -> str:
    return (
        f"Мониторинг: {'включен' if is_enabled else 'выключен'}\n"
        f"Kwork-сессия: {'валидна' if session_is_valid else 'не настроена'}\n"
        f"Порог релевантности: {settings_row.relevance_threshold if settings_row else 70}"
    )


def format_settings_text(settings_row: SettingsORM | None) -> str:
    if settings_row is None:
        return "Настройки не найдены."

    return (
        f"Порог: {settings_row.relevance_threshold}\n"
        f"Категории: {', '.join(settings_row.categories) if settings_row.categories else 'не заданы'}\n"
        f"Ключевые слова: {', '.join(settings_row.keywords) if settings_row.keywords else 'не заданы'}\n"
        f"Стоп-слова: {', '.join(settings_row.stop_words) if settings_row.stop_words else 'не заданы'}\n"
        f"Авторежим: {'вкл' if settings_row.auto_mode else 'выкл'}"
    )


def format_order_card(order: OrdersORM, score: int, reason: str, reply: RepliesORM) -> str:
    title = escape(order.title or "Без названия")
    budget = escape(order.budget or "не указан")
    category = escape(order.category or "не указана")
    description = escape((order.description or "")[:800])
    reply_text = escape(reply.text or "")
    ai_price = f"{reply.proposed_price} руб." if reply.proposed_price else "не указана"
    ai_days = f"{reply.proposed_days} дн." if reply.proposed_days else "не указан"

    if order.url:
        link = f'<a href="{escape(order.url, quote=True)}">Открыть заказ</a>'
    else:
        link = "Ссылка не указана"

    return (
        f"<b>{title}</b>\n"
        f"Бюджет заказчика: {budget}\n"
        f"Цена отклика: {ai_price}\n"
        f"Срок: {ai_days}\n"
        f"Категория: {category}\n"
        f"Ссылка: {link}\n\n"
        f"<b>Описание</b>\n{description or 'Описание отсутствует'}\n\n"
        f"<b>Оценка ИИ</b>: {score}/100\n"
        f"<b>Причина</b>: {escape(reason or 'Не указана')}\n\n"
        f"<b>Текст отклика</b>\n{reply_text or 'Текст вы пишете сами. Нажмите кнопку и отправьте свой вариант одним сообщением.'}"
    )


def format_sent_reply_card(order: OrdersORM, reply: RepliesORM) -> str:
    description = escape((order.description or "")[:800])
    reply_text = escape(reply.text or "")
    title = escape(order.title or "Без названия")
    budget = escape(order.budget or "не указан")
    category = escape(order.category or "не указана")
    sent_price = escape(str(reply.proposed_price)) if reply.proposed_price else "не указана"
    sent_days = escape(str(reply.proposed_days)) if reply.proposed_days else "не указан"

    if order.url:
        link = f'<a href="{escape(order.url, quote=True)}">Открыть заказ</a>'
    else:
        link = "Ссылка не указана"

    return (
        "<b>Отклик отправлен заказчику</b>\n"
        f"<b>Заказ:</b> {title}\n"
        f"<b>Бюджет заказчика:</b> {budget}\n"
        f"<b>Цена отправки:</b> {sent_price}\n"
        f"<b>Срок:</b> {sent_days}\n"
        f"<b>Категория:</b> {category}\n"
        f"<b>Ссылка:</b> {link}\n\n"
        f"<b>Описание</b>\n{description or 'Описание отсутствует'}\n\n"
        f"<b>Отправленный отклик</b>\n{reply_text or 'Текст отклика пустой'}"
    )
