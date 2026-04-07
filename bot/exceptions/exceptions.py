class BaseBotException(Exception):
    pass


class SettingsException(BaseBotException):
    pass


class DataBaseException(BaseBotException):
    pass


class KworkAuthException(BaseBotException):
    pass


class KworkClientException(BaseBotException):
    pass


class AIServiceException(BaseBotException):
    pass
