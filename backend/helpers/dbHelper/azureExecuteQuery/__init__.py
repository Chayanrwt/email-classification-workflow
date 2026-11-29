
from typing import Optional
from sqlalchemy import text
from fastapi import HTTPException

from helpers.dbHelper import execute_query
from helpers.logger import get_logger

logger = get_logger("azureExecuteQuery")

def get_prompts_db(db, usecase: str, module: str):
    query = text("""
        SELECT * FROM get_prompts(:usecase, :module)
    """)
    try:
        # Execute the query
        result = execute_query(db, query, {"usecase": usecase, "module": module})
        return result

    except Exception as e:
        raise HTTPException(status_code=401, detail="Error executing get_prompts_db")

def get_emailid_from_exclusion_list_db(db, var_email: str):
    """
    Executes a query to fetch email details and body from the database.
    Returns the email body with the key 'body'.
    """
    query = text("""
        SELECT * FROM get_emailid_from_exclusion_list(:emailid)
    """)
    try:
        # Execute the query
        result = execute_query(db, query, {"emailid": var_email})
        return result

    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Error executing get_emailid_from_exclusion_list_db: {str(e)}")



def insert_mail_body_db(db, id: str, messageid: str, conversationid: str, hasattachments: bool, subject: str,
 importance: str, ishtml: bool, sender: str, torecipients: str, ccrecipients: Optional[str], bccrecipients: Optional[str], 
 usecase: str, module: str, email_body_id: Optional[str], bodypreview: Optional[str], body: Optional[str]):
                       
        
    """
    Executes a query to fetch email data based on specific conditions with search and pagination.
    """
    query = text("""
        SELECT * FROM insert_mail_body(:id, :messageid, :conversationid, :hasattachments, :subject,
        :importance, :ishtml, :sender, :torecipients, :ccrecipients, :bccrecipients, :usecase, :module,
        :email_body_id, :bodypreview, :body)
    """)
    
    # Execute the query with parameters
    result = execute_query(db, query, {
        "id": id,
        "messageid": messageid,
        "conversationid": conversationid,
        "hasattachments": hasattachments,
        "subject": subject,
        "importance": importance,
        "ishtml": ishtml,
        "sender": sender,
        "torecipients": torecipients,
        "ccrecipients": ccrecipients,
        "bccrecipients": bccrecipients,
        "usecase": usecase,
        "module": module,
        "email_body_id": email_body_id,
        "bodypreview": bodypreview,
        "body": body
    })
    db.commit()
    return result

def insert_from_email_logs_db(db, email_log_id, messageid, status, errormessage):
    query = text("""
        SELECT * FROM insert_email_logs(:email_log_id, :messageid, :status, :errormessage);
    """)
    try:
        result = execute_query(db, query, {
            "email_log_id": email_log_id,
            "messageid": messageid,
            "status": status,
            "errormessage": errormessage
        })
        db.commit()
        return result
    except Exception as e:
        print({e})
        raise HTTPException(status_code=401, detail="Error executing insert_from_email_logs_db")
    

def insert_from_email_attachments_db(db, email_attachment_id, messageid, 
attachment_name, attachment_path):
    query = text("""
        SELECT * FROM insert_from_email_attachments(:email_attachment_id, :messageid, :attachment_name, 
        :attachment_path);
    """)
    try:
        result = execute_query(db, query, {
            "email_attachment_id": email_attachment_id,
            "messageid": messageid,
            "attachment_name": attachment_name,
            "attachment_path": attachment_path,
        })
        db.commit()
        return result
    except Exception as e:
        print({e})
        raise HTTPException(status_code=401, detail="Error executing insert_from_email_attachments_db")


def insert_from_llm_response_db(db, llm_response_id, messageid, query_type,
        response):
    query = text("""
        SELECT * FROM insert_from_llm_response(:llm_response_id, :messageid, :query_type, 
        :response);
    """)
    try:
        result = execute_query(db, query, {
            "llm_response_id": llm_response_id,
            "messageid": messageid,
            "query_type": query_type,
            "response": response,
        })
        db.commit()
        return result
    except Exception as e:
        print({e})
        raise HTTPException(status_code=401, detail="Error executing insert_from_llm_response")
    


  
# #############################################################################
# # Exclsuion list func 
# ##############################################################################

from typing import Optional, List
from sqlalchemy import text
from fastapi import HTTPException
from helpers.dbHelper import execute_query
import uuid
from datetime import datetime, date

def _convert_to_json_serializable(result):
    """
    Helper function to convert UUID and datetime objects to JSON serializable formats.
    """
    if not result:
        return result
    
    converted_result = []
    for row in result:
        if isinstance(row, dict):
            converted_row = {}
            for key, value in row.items():
                if isinstance(value, uuid.UUID):
                    converted_row[key] = str(value)
                elif isinstance(value, (datetime, date)):
                    converted_row[key] = value.isoformat()
                else:
                    converted_row[key] = value
            converted_result.append(converted_row)
        else:
            converted_result.append(row)
    
    return converted_result


def add_to_exclusion_list_db(db, values: List[str], company: Optional[str], type_param: str):
    """
    Adds single or bulk entries to the exclusion list.
    """
    query = text("""
        SELECT * FROM add_to_exclusion_list(:values, :company, :type_param)
    """)
    try:
        result = execute_query(db, query, {
            "values": values,
            "company": company,
            "type_param": type_param
        })
        db.commit()
        return _convert_to_json_serializable(result)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500, 
            detail=f"Error executing add_to_exclusion_list_db: {str(e)}"
        )


def get_all_exclusion_list_db(db, company: Optional[str], type_param: str):
    """
    Fetches all entries from the exclusion list.
    """
    query = text("""
        SELECT * FROM get_all_exclusion_list(:company, :type_param)
    """)
    try:
        result = execute_query(db, query, {
            "company": company,
            "type_param": type_param
        })
        return _convert_to_json_serializable(result)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error executing get_all_exclusion_list_db: {str(e)}"
        )


def remove_from_exclusion_list_db(db, values: List[str], company: Optional[str], type_param: str):
    """
    Removes single or bulk entries from the exclusion list.
    """
    query = text("""
        SELECT * FROM remove_from_exclusion_list(:values, :company, :type_param)
    """)
    try:
        result = execute_query(db, query, {
            "values": values,
            "company": company,
            "type_param": type_param
        })
        db.commit()
        return _convert_to_json_serializable(result)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Error executing remove_from_exclusion_list_db: {str(e)}"
        )


def check_exclusion_list_db(db, values: List[str], company: Optional[str], type_param: str):
    """
    Checks if entries exist in the exclusion list.
    """
    query = text("""
        SELECT * FROM check_exclusion_list(:values, :company, :type_param)
    """)
    try:
        result = execute_query(db, query, {
            "values": values,
            "company": company,
            "type_param": type_param
        })
        return _convert_to_json_serializable(result)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error executing check_exclusion_list_db: {str(e)}"
        )


def get_exclusion_entry_db(db, emailid: str, company: Optional[str], type_param: str):
    """
    Fetches exclusion entries that match the email (exact/domain/local-part).
    """
    query = text("""
        SELECT * FROM get_exclusion_entry(:emailid, :company, :type_param)
    """)
    try:
        result = execute_query(db, query, {
            "emailid": emailid,
            "company": company,
            "type_param": type_param
        })
        return _convert_to_json_serializable(result)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error executing get_exclusion_entry_db: {str(e)}"
        )

##################################################################################
    
    