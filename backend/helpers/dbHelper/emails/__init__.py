
from typing import Optional
from sqlalchemy import text
from fastapi import HTTPException

from helpers.dbHelper import execute_query

def get_email_details_from_db(db, var_id: str):
    """
    Executes a query to fetch email details and body from the database.
    Returns the email body with the key 'body'.
    """
    query = text("""
        SELECT * FROM get_email_body(:id)
    """)
    try:
        # Execute the query
        result = execute_query(db, query, {"id": var_id})
        return result[0]

    except Exception as e:
        raise HTTPException(status_code=401, detail="Error executing get_email_details_from_db")



def get_emails_from_db(db, to_recipients: str, usecase: str, module: str, search: Optional[str],
                       sender: Optional[str], subject: Optional[str], status: Optional[str], offset: int, limit: int):
    """
    Executes a query to fetch email data based on specific conditions with search and pagination.
    """
    query = text("""
        SELECT * FROM get_emails(:to_recipients, :usecase, :module, :offset, :limit, :search, :sender, :subject, :status)
    """)
    
    # Execute the query with parameters
    result = execute_query(db, query, {
        "to_recipients": to_recipients,
        "usecase": usecase,
        "module": module,
        "search": search,
        "sender": sender,
        "subject": subject,
        "status": status,
        "offset": offset,
        "limit": limit,
    })
    return result

def captureFeedback(db, annotated):
    query = text("""
        SELECT * FROM insert_annotated_data(:message_id, :category, :status, :summary, :emailId);
    """)
    try:
        result = execute_query(db, query, {
            "message_id": annotated.id,
            "category": annotated.category,
            "status": annotated.status,
            "summary": annotated.summary,
            "emailId": annotated.emailId
        })
        db.commit()
        return result
    except Exception as e:
        print({e})
        raise HTTPException(status_code=401, detail="Error executing captureFeedback")
    