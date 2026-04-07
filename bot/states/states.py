from aiogram.fsm.state import State, StatesGroup


class AuthFSM(StatesGroup):
    cookies = State()
    login = State()
    password = State()
    two_factor_code = State()


class SettingsFSM(StatesGroup):
    threshold = State()
    categories = State()
    keywords = State()
    stop_words = State()
    style = State()


class ReplyEditFSM(StatesGroup):
    text = State()
