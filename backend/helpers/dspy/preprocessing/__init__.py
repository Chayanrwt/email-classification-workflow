import os
import json
import pandas as pd
import dspy
# from dspy.evaluate import Evaluate
# from dspy.teleprompt import BootstrapFewShot, BootstrapFewShotWithRandomSearch
from pydantic import BaseModel, Field, condecimal
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import RecognizerResult, OperatorConfig

# Use centralized logger for Azure Application Insights
from helpers.logger import get_logger

logger = get_logger("dspy.preprocessing")

def cleaning_text(comments):
    analyzer = AnalyzerEngine()
    anonymizer = AnonymizerEngine()            
    

    analyzer_results = analyzer.analyze(
                                        text=comments,
                                        entities=["PERSON", "PHONE_NUMBER", "EMAIL_ADDRESS"],
                                        language='en'
                                     )

    custom_anonymized_results = anonymizer.anonymize(
                                                    text = comments,
                                                    analyzer_results = analyzer_results
                                                   )
    return custom_anonymized_results.text



# Data preprocessing function with error handling
def data_preprocess(email_data):
    """Preprocess email data using Azure connection."""
    try:
        conversation = cleaning_text(email_data)  # Process the email data
        print("Classification Result:", conversation)  # Output the result
        return conversation


    except Exception as e:
        print(f"Error during data preprocessing: {e}")
        return {"error": f"Data preprocessing failed: {e}"}




# for prediction 


def read_and_clean_data(file_path):
    """
    Read data from an Excel file and clean the 'Activity Sub Type' and filter by relevant types.
    
    Parameters:
    - file_path: Path to the Excel file to read.
    
    Returns:
    - df_clean: Cleaned DataFrame after applying necessary transformations.
    """
    # Read data from Excel and select relevant columns
    df = pd.read_excel(file_path, usecols=['CCN', 'Comments', 'Activity Sub Type', 'Created Date', 'Updated Date'], nrows=10)
    
    # Clean 'Activity Sub Type' values
    df.loc[df["Activity Sub Type"] == "Servc", "Activity Sub Type"] = "Service"
    
    # Filter the rows for 'Service' and 'Sales' in 'Activity Sub Type'
    df = df[df['Activity Sub Type'].isin(['Service', 'Sales'])]
    
    # Convert 'Created Date' to string format
    df["Created Date"] = df["Created Date"].astype(str)
    
    return df

def initialize_comments(df):
    """
    Initialize the 'Comments' column with a prefix based on the 'Created Date'.
    
    Parameters:
    - df: DataFrame containing the necessary columns.
    
    Returns:
    - df: DataFrame with updated 'Comments' column.
    """
    # df["Comments"] = "MAIL INITIATED ON: " + df["Created Date"] + " " + df["Comments"]
    return df

def combine_comments(comments_series):
    """
    Combine multiple comments for the same CCN and Activity Sub Type into a single string.
    First comment is prefixed with 'MAIL INITIATED ON:', subsequent ones with 'MAIL UPDATED ON:'.
    
    Parameters:
    - comments_series: Series of comments for a specific group (CCN, Activity Sub Type).
    
    Returns:
    - combined_comments: Single string combining all comments.
    """
    if comments_series.empty:
        return ""  # Return empty string if no comments exist
    
    first_comment = comments_series.iloc[0]
    # Safely handle cases where there might not be any ':' in the comment string
    updated_comments = []
    for comment in comments_series[1:]:
        if ": " in comment:
            updated_comments.append("MAIL UPDATED ON: " + comment.split(": ", 1)[1])
        else:
            updated_comments.append("MAIL UPDATED ON: " + comment)
    
    combined_comments = "\n".join([first_comment] + updated_comments) + "\n--MAIL TRAIL ENDS--"
    return combined_comments


def process_comments(df):
    """
    Group the data by 'CCN' and 'Activity Sub Type', then combine the 'Comments' for each group.
    
    Parameters:
    - df: DataFrame containing the necessary columns.
    
    Returns:
    - class_df: DataFrame with grouped 'Comments' and updated 'Activity Sub Type'.
    """
    # Group by 'CCN' and 'Activity Sub Type' and apply the comment combining function
    class_df = df.groupby(["CCN", "Activity Sub Type"]).agg({
        "Comments": combine_comments
    }).reset_index()
    
    # Correct the 'Activity Sub Type' if necessary
    class_df.loc[class_df['Activity Sub Type'].str.endswith('Sales'), 'Activity Sub Type'] = 'Sales'
    class_df.loc[class_df['Activity Sub Type'].str.endswith('Service'), 'Activity Sub Type'] = 'Service'
    
    # Convert 'CCN' to string
    class_df['CCN'] = class_df['CCN'].astype(str)
    
    return class_df

def cleaning_text(comments):
    analyzer = AnalyzerEngine()
    anonymizer = AnonymizerEngine()            

    analyzer_results = analyzer.analyze(
                                        text=comments,
                                        entities=["PERSON", "PHONE_NUMBER", "EMAIL_ADDRESS"],
                                        language='en'
                                     )

    custom_anonymized_results = anonymizer.anonymize(
                                                    text = comments,
                                                    analyzer_results = analyzer_results
                                                   )
    return custom_anonymized_results.text
    

def read_file_matrix(file_path):
    """
    Main function to orchestrate the reading, cleaning, and processing of the data.
    
    Parameters:
    - file_path: Path to the Excel file to process.
    
    Returns:
    - class_df: Final processed DataFrame.
    """
    # Step 1: Read and clean the data
    df = read_and_clean_data(file_path)
    
    # Step 2: Initialize 'Comments' with a prefix based on 'Created Date'
    df = initialize_comments(df)
    
    # Step 3: Process the comments by grouping and combining
    class_df = process_comments(df)

    for i,row in class_df.iterrows():
        class_df.at[i, 'Comments'] = cleaning_text(row['Comments'])
    
    # Output the final shape and class_df for verification
    print(f"Processed DataFrame shape: {class_df.shape}")

    return class_df



def create_the_classification_category(df):
    from helpers.dspy.prediction import getprediction
    class_df = df.copy()

    # Initialize the new column
    class_df["predicted_category"] = ""

    # Loop through the selected indices and classify the emails
    for index, row in class_df.iterrows():  # Corrected the loop to use 'index' and 'row'
        
        print("YYYYYYYYYYYYYY")
        
        # Get the email content for the current row
        email_content = row['Comments']  # Access email content correctly
        
        # Print email content for debugging purposes
        print(f"Classifying email {index} - Content: {email_content}")

        # Call your classification function (replace with actual logic)
        conversation = getprediction(email_content)
        
        # Print the classification result for debugging purposes
        print(f"Classified as: {conversation}")

        # Store the classification result in the predicted_category column
        class_df.at[index, "predicted_category"] = conversation["category"]

        output_file_path = "Classified_Enterprise_Email_Activity.csv"  # Avoid overwriting the original file

        try:
            class_df.to_csv(output_file_path, index=False)  # Save the modified DataFrame
            logger.info(f"Classification complete. Results saved to {output_file_path}")
        except Exception as e:
            logger.error(f"Error saving the CSV file: {e}")
            raise
            
        return class_df

    # try:
    #     class_df.to_csv(output_file_path, index=False)  # Save the modified DataFrame
    #     logger.info(f"Classification complete. Results saved to {output_file_path}")
    # except Exception as e:
    #     logger.error(f"Error saving the CSV file: {e}")
    #     raise





    






















