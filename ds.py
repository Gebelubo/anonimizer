import pandas as pd

splits = {'val_5k': 'data/mmbert_small_41400/val_5k.parquet', 'holdout_pii': 'data/mmbert_small_41400/holdout_pii.parquet', 'negatives': 'data/mmbert_small_41400/negatives.parquet'}
df = pd.read_parquet("hf://datasets/arthrod/gliner-opf-ptbr-pii-bench-v1/" + splits["val_5k"])
df.to_csv("dataset.csv", index=False)
df = df.head(20)
df.to_csv("dataset_partitioned.csv", index=False)
