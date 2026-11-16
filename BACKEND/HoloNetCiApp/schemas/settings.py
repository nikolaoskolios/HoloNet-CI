from pydantic import BaseModel


class SignupSettings(BaseModel):
    self_signup_enabled: bool
