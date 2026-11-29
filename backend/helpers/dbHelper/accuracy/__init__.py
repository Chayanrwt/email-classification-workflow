
from sqlalchemy import text

def get_data_for_nfr(db, accuracy, from_date_utc, to_date_utc):
    from helpers.dbHelper import execute_query
    # Query to get the predictions and actual categories
    query = text("""
        SELECT * FROM get_data_for_nfr(:usecase, :module, :from_date_utc, :to_date_utc)
    """)
    result = execute_query(db, query, {
        "usecase": accuracy.usecase,
        "module": accuracy.module,
        "from_date_utc": from_date_utc,  # Make sure this is a datetime with timezone
        "to_date_utc": to_date_utc       # Make sure this is a datetime with timezone
    })
    return result