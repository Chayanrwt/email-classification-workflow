import os
import json
import pandas as pd
import dspy
import time
# from dspy.evaluate import Evaluate
# from dspy.teleprompt import BootstrapFewShot, BootstrapFewShotWithRandomSearch
from pydantic import BaseModel, Field, condecimal
from typing import Literal

# Use centralized logger for Azure Application Insights
from helpers.logger import get_logger

logger = get_logger("dspy.prediction")

# Constants for Azure services
API_KEY = os.getenv("AZURE_ACCOUNT_KEY")
ENDPOINT = os.getenv("AZURE_ACCOUNT_ENDPOINT")
# Define the QA Task
class QA(dspy.Signature):
    """Classify or categorize the email into PRE CRUISE, POST CRUISE, or DURING CRUISE, and provide confidence and evidence."""
    
    question: str = dspy.InputField(desc="Email conversation between customer and cruise vacation consultant.")
    answer: Literal['PRE CRUISE', 'POST CRUISE', 'DURING CRUISE'] = dspy.OutputField(desc="The cruise phase category of the email.")
    confidence1: float = dspy.OutputField(desc="Confidence score of the classification (0 <= Confidence <= 1).")
    evidence: dict[str, list[str]] = dspy.OutputField(desc="Supporting evidence for claims.")
    # evidence: Dict[str, List[str]] = dspy.OutputField(desc="Supporting evidence extracted from the email.")
# Initialize the Classifier
# predict = dspy.Predict(QA)

# # Test with a sample question
# question = "To which category (PRE CRUISE, POST CRUISE, DURING CRUISE) does the email belong?: Email from guest complaining about embarkation delays and TV issues during the trip."
# prediction = predict(question=question)

# Chain of Thought (CoT) Classifier
class CoTSR(dspy.Module):  
    """Chain of Thought (CoT) for cruise email classification."""
    def __init__(self):
        super().__init__()
        self.generate_answer = dspy.ChainOfThought(QA, n=2, temperature=0.0)  # Define a CoT sub-module
        self.generate_answer = dspy.asyncify(self.generate_answer)

    def forward(self, question):
        return self.generate_answer(question=question)
    
class Classify(dspy.Signature):
    """Classify or categorize the email either into Sales or Service. Provide the confidence value also."""
 
    question: str = dspy.InputField(desc="Email conversation between customer and cruize vacation consulatant.")
    answer: Literal['Sales', 'Service'] = dspy.OutputField(desc="Answer in one word only.")
    confidence: float = dspy.OutputField(desc="0.0<=Confidence<=1.0")
    # evidence: dict[str, list[str]] = dspy.OutputField(desc="Supporting evidence for claims.")


class CoT(dspy.Module):  # let's define a new module
    def __init__(self):
        super().__init__()
        # here we declare the chain of thought sub-module, so we can later compile it (e.g., teach it a prompt)
        self.generate_answer = dspy.ChainOfThought(Classify, n=1, temperature=0.0)
        self.generate_answer = dspy.asyncify(self.generate_answer)

    
    def forward(self, question):
        return self.generate_answer(question=question)  # here we use the module


async def getprediction(comments):  
    """Sets up Azure OpenAI connection using dspy and performs prediction using a CoT chain."""
    
    def initialize_openai_connection():
        """Initializes Azure OpenAI connection and returns the configured model."""
        try:
            lm = dspy.AzureOpenAI(
                model='gpt-4o-mini', 
                api_key=API_KEY, 
                api_base=ENDPOINT, 
                api_version='2024-02-15-preview'
            )
            # lm = dspy.LM(
            #     'azure/gpt-4o-mini',
            #         # provider='azure',
            #         api_base=ENDPOINT,
            #         api_key=API_KEY,
            #         cache=False,
            #         temperature=0.0,
            #         api_version='2024-02-15-preview'
            #     )
            dspy.configure(lm=lm)
            # dspy.settings.configure(lm=lm, async_max_workers=4) # default is 8
            return lm
        except Exception as e:
            logger.error(f"Error setting up Azure connection: {e}")
            raise RuntimeError(f"Failed to set up Azure OpenAI connection: {str(e)}")

    def load_cot_chain_model():
        """Loads the CoT chain model with retry logic."""
        retries = 3
        for attempt in range(retries):
            try:
                if not os.path.exists("cot_compiled_2.json"):
                    raise FileNotFoundError("The CoT model file 'cot_compiled_2.json' was not found.")
                
                cot_chain = CoT()
                cot_chain.load("cot_compiled_2.json")
                return cot_chain
            except FileNotFoundError as e:
                logger.info(f"File not found: {e}")
                raise
            except Exception as e:
                logger.error(f"Attempt {attempt + 1} to load CoT model failed: {e}")
                if attempt < retries - 1:
                    logger.error("Retrying...")
                    time.sleep(2)  # Wait before retrying
                else:
                    logger.error("Failed to load CoT model after multiple attempts.")
                    raise RuntimeError(f"Failed to load CoT model after {retries} attempts: {str(e)}")

    try:
        # Initialize OpenAI connection
        initialize_openai_connection()

        # Load CoT chain model with retry logic
        cot_chain = load_cot_chain_model()

        # Get the response from CoT chain
        response = await cot_chain(question=comments)        
        response_data = {
            "category": response.answer,
            "confidence_score": float(response.confidence)
        }

        # Categorize based on confidence score
        if response_data['confidence_score'] < 0.8:
            response_data['category'] = ''

        return response_data

    except Exception as e:
        # Handle general errors in prediction
        logger.error(f"Error in prediction flow: {e}")
        # raise RuntimeError(f"Prediction failed: {e}")



async def getpredictionSRType(comments):  
    """Sets up Azure OpenAI connection using dspy and performs prediction using a CoT chain."""
    
    def initialize_openai_connection():
        """Initializes Azure OpenAI connection and returns the configured model."""
        try:
            lm = dspy.AzureOpenAI(
                model='gpt-4o-mini', 
                api_key=API_KEY, 
                api_base=ENDPOINT, 
                api_version='2024-02-15-preview'
            )
            # lm = dspy.LM(
            #     'azure/gpt-4o-mini',
            #         # provider='azure',
            #         api_base=ENDPOINT,
            #         api_key=API_KEY,
            #         cache=False,
            #         temperature=0.0,
            #         api_version='2024-02-15-preview'
            #     )
            dspy.configure(lm=lm)
            # dspy.settings.configure(lm=lm, async_max_workers=4) # default is 8
            return lm
        except Exception as e:
            logger.error(f"Error setting up Azure connection: {e}")
            raise RuntimeError("Failed to set up Azure OpenAI connection") from e

    def load_cotsr_chain_model():
        """Loads the CoTSR chain model with retry logic."""
        retries = 3
        for attempt in range(retries):
            try:
                if not os.path.exists("optimized_cot_SR2.json"):
                    raise FileNotFoundError("The CoTSR model file 'optimized_cot_SR2.json' was not found.")
                
                cot_chain = CoTSR()
                cot_chain.load("optimized_cot_SR2.json")
                return cot_chain
            except FileNotFoundError as e:
                logger.error(f"File not found: {e}")
                raise
            except Exception as e:
                logger.error(f"Attempt {attempt + 1} to load CoTSR model failed: {e}")
                if attempt < retries - 1:
                    logger.error("Retrying...")
                    time.sleep(2)  # Wait before retrying
                else:
                    logger.error("Failed to load CoTSR model after multiple attempts.")
                    raise RuntimeError(f"Failed to load CoTSR model after {retries} attempts: {str(e)}")

    try:
        # Initialize OpenAI connection
        initialize_openai_connection()

        # Load CoTSR chain model with retry logic
        cot_chain = load_cotsr_chain_model()

        
        # Get the response from CoT chain
        response = await cot_chain(question=comments)
        response_data = {
            "category": response.answer,
            "confidence_score": response.confidence1
        }
 
        if any(value == '' for value in response_data.values()):
            response_data = {
                            "category": 'Uncategorized',
                            "confidence_score": 0.0
                        }
 
        elif float(response_data['confidence_score']) < 0.8:
            response_data['category'] = 'Uncategorized'
       
        return response_data
    except Exception as e:
        # Handle general errors in prediction
        logger.error(f"Error in prediction flow: {e}")
        # raise RuntimeError("Prediction failed") from e

    