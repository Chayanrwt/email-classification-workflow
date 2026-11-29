from sklearn.metrics import precision_recall_fscore_support, accuracy_score




def evaluate_matrix(df):


    print(df["Activity Sub Type"], df["predicted_category"])

    # # Extract actual and predicted answers
    # actual_answers = [pred['example_answer'] for pred in predictions]
    # predicted_answers = [pred['pred_answers'] for pred in predictions]

    # # Calculate Exact Match Accuracy
    # exact_match_accuracy = accuracy_score(actual_answers, predicted_answers)
    # print(f"Exact Match Accuracy: {exact_match_accuracy:.2f}")

    # # Calculate Precision, Recall, F1 Score
    # precision, recall, f1, _ = precision_recall_fscore_support(
    #     actual_answers,
    #     predicted_answers,
    #     average='weighted'  # Adjust this for binary classification if needed
    # )

    # print("\n=== Metrics ===")
    # print(f"Precision: {precision:.2f}")
    # print(f"Recall: {recall:.2f}")
    # print(f"F1 Score: {f1:.2f}")
