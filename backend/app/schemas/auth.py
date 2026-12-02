from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    """Schema for login request."""
    username_or_email: str = Field(..., description="Username or email address")
    password: str = Field(..., min_length=1)
    remember_me: bool = Field(False, description="Keep this device signed in until the user logs out")
    
    class Config:
        json_schema_extra = {
            "example": {
                "username_or_email": "admin",
                "password": "password123"
            }
        }


class TokenResponse(BaseModel):
    """Schema for token response."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    """Schema for refresh token request."""
    refresh_token: str



