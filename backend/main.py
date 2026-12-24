"""The web server: REST API, the MCP server at /mcp, and the Genie web page."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from anyio import to_thread
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend import agent, commerce, config
from backend.auth import create_token, password_ok, passwords, user_id_from_token
from backend.db import Chat, Session, User
from backend.mcp_server import mcp
from backend.rules import clean_allergens, clean_diet
from backend.seed import seed

# The SDK's host check protects servers without login on a laptop. Ours is public and every request needs a token.
mcp_app = mcp.streamable_http_app(
    stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


def advance_orders() -> None:
    with Session() as db:
        commerce.advance_all(db)


async def simulator() -> None:
    while True:
        await asyncio.sleep(15)
        try:
            await to_thread.run_sync(advance_orders)
        except Exception as error:  # a sleeping database must not stop the simulator
            print("simulator:", error)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await to_thread.run_sync(seed)
    task = asyncio.create_task(simulator())
    async with mcp.session_manager.run():
        yield
    task.cancel()


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)


@app.exception_handler(commerce.CommerceError)
def commerce_error(request, error):
    return JSONResponse({"detail": str(error)}, status_code=409)


# ---------- who is calling ----------

def database():
    with Session() as db:
        yield db


def bearer(credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer())) -> str:
    return credentials.credentials


def current_user(token: str = Depends(bearer), db=Depends(database)) -> User:
    user_id = user_id_from_token(token)
    if user_id is None:
        raise HTTPException(401, "Invalid or expired token")
    return db.get(User, user_id)


# ---------- accounts ----------

class Profile(BaseModel):
    diet: str = "veg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    budget: int = Field(config.DEFAULT_BUDGET, gt=0, le=100000)
    address: str = Field("", max_length=300)

    @field_validator("diet")
    @classmethod
    def check_diet(cls, value):
        return clean_diet(value)

    @field_validator("allergens")
    @classmethod
    def check_allergens(cls, value):
        return clean_allergens(value)

    @field_validator("city")
    @classmethod
    def check_city(cls, value):
        city = {"Bangalore": "Bengaluru", "Bombay": "Mumbai", "New Delhi": "Delhi"}.get(value.strip().title(),
                                                                                     value.strip().title())
        if city not in config.CITY_CENTRES:
            raise ValueError(f"city must be one of {', '.join(config.CITY_CENTRES)}")
        return city

    def values(self) -> dict:
        return {"diet": self.diet, "allergens": self.allergens, "city": self.city, "budget": self.budget,
                "address": self.address.strip() or f"City centre, {self.city}"}


class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)


class SignUp(Login, Profile):
    pass


@app.post("/api/auth/signup", status_code=201)
def sign_up(body: SignUp, db=Depends(database)):
    user = User(email=body.email.lower(), password_hash=passwords.hash(body.password), **body.values())
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "This email already has an account")
    token = create_token(db, user.id)
    db.commit()
    return {"token": token}


@app.post("/api/auth/login")
def log_in(body: Login, db=Depends(database)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not password_ok(user, body.password):
        raise HTTPException(401, "Wrong email or password")
    token = create_token(db, user.id)
    db.commit()
    return {"token": token}


@app.post("/api/eval/token")
def eval_token(body: Profile, db=Depends(database)):
    """A fresh throwaway user for automated tests. Nobody can log in to it with a password."""
    user = User(email=f"eval-{secrets.token_hex(8)}@test.local", password_hash="!", **body.values())
    db.add(user)
    db.flush()
    token = create_token(db, user.id)
    db.commit()
    return {"token": token}


def profile_view(user: User) -> dict:
    return {"email": user.email, "diet": user.diet, "allergens": user.allergens, "city": user.city,
            "budget": user.budget, "address": user.address}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return profile_view(user)


@app.put("/api/me")
def update_me(body: Profile, user: User = Depends(current_user), db=Depends(database)):
    for key, value in body.values().items():
        setattr(user, key, value)
    db.commit()
    return profile_view(user)


# ---------- commerce ----------

@app.get("/api/search")
def search(query: str = "", cuisine: str = "", veg_only: bool = False, max_price: int = 0, min_rating: float = 0,
           max_eta_minutes: int = 0, open_only: bool = True, user: User = Depends(current_user), db=Depends(database)):
    return commerce.search(db, user, query=query, cuisine=cuisine, diet="veg" if veg_only else "", max_price=max_price,
                           min_rating=min_rating, max_eta_minutes=max_eta_minutes, open_only=open_only)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(current_user), db=Depends(database)):
    return commerce.menu(db, user, restaurant_id)


@app.get("/api/cart")
def cart(user: User = Depends(current_user), db=Depends(database)):
    return commerce.cart_view(db, user)


class CartChange(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: str = Field("add", pattern="^(add|set)$")
    replace_cart: bool = False


@app.post("/api/cart")
def change_cart(body: CartChange, user: User = Depends(current_user), db=Depends(database)):
    return commerce.add_to_cart(db, user, body.dish_id, body.quantity, body.mode, body.replace_cart)


@app.post("/api/orders/preview")
def preview(user: User = Depends(current_user), db=Depends(database)):
    return commerce.preview(db, user)


class PlaceOrder(BaseModel):
    confirmation_id: str


@app.post("/api/orders")
def place(body: PlaceOrder, user: User = Depends(current_user), db=Depends(database)):
    return commerce.place_order(db, user, body.confirmation_id)


@app.get("/api/orders")
def orders(user: User = Depends(current_user), db=Depends(database)):
    return commerce.recent_orders(db, user)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: int, user: User = Depends(current_user), db=Depends(database)):
    return commerce.cancel(db, user, order_id)


# ---------- Genie ----------

class Message(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@app.post("/api/chat")
def chat(body: Message, token: str = Depends(bearer), user: User = Depends(current_user)):
    user_id = user.id

    async def events():
        try:
            async for event in agent.chat(user_id, token, body.text):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except BaseException as error:
            if isinstance(error, (asyncio.CancelledError, GeneratorExit)):
                raise
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            print("chat error:", repr(error))
            known = isinstance(error, agent.LLMError)
            yield json.dumps({"type": "error", "text": str(error) if known else "Something went wrong. Please try again."}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.delete("/api/chat")
def clear_chat(user: User = Depends(current_user), db=Depends(database)):
    saved = db.get(Chat, user.id)
    if saved:
        db.delete(saved)
        db.commit()
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).resolve().parent.parent / "web" / "index.html")


# Last, because it answers every path the routes above did not: /mcp and its auth metadata.
app.mount("/", mcp_app)
