
from fastapi import HTTPException
from sqlalchemy import text

# Use centralized logger for Azure Application Insights
from helpers.logger import get_logger

logger = get_logger("dbHelper.login")
from helpers.dbHelper import execute_query

from passlib.context import CryptContext
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

def fetch_user_by_email(db, email: str):
    """
    Executes a query to fetch user details from the database by email.
    """
    query = text("""
        SELECT * FROM fetch_user_by_emailid(:email)
    """)
    result = execute_query(db, query, {
        "email": email
    })
    return result

def hash_password(password):
    return pwd_context.hash(password)

def verify_password(input_password: str, stored_hash: str):
    """
    Verifies the provided password against the stored hashed password.
    """
    if not pwd_context.verify(input_password, stored_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")


def insert_new_user(db, emailid: str, password: str, role: str, usecase: str):
    """
    Executes a query to insert a new user into the database.
    """
    query = text("""
        SELECT * FROM insert_new_user(:emailid, :password, :role, :usecase);
    """)
    try:
        result = execute_query(db, query, {
            "emailid": emailid,
            "password": password,
            "role": role,
            "usecase": usecase
        })
        db.commit()
        return result
    except Exception as e:
        raise HTTPException(status_code=401, detail="Error executing insert_new_user")

