from sklearn.metrics import precision_score, \
    recall_score, confusion_matrix, classification_report, \
    accuracy_score, f1_score
import pandas as pd, numpy as np

def classification_metrics(data):

    df = pd.DataFrame.from_dict(data)
 
    list_1 = []
    list_2 = []
    for i, value in df[0].items():
        list_1.append(value[1])
    for i, value in df[1].items():
        list_2.append(value[1])

    dict_data = {'Accuracy': float(accuracy_score(list_1, list_2)),
            'F1 score': float(f1_score(list_1, list_2, average='macro')),
            'Recall': float(recall_score(list_1, list_2, average='macro')),
            'Precision': float(precision_score(list_1, list_2, average='macro')),
            'clasification report': classification_report(list_1, list_2),
            'confussion matrix': str(confusion_matrix(list_1, list_2))
            }

    return dict_data

