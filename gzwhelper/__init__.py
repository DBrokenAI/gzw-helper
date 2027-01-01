import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")      # before numpy: it sets half a gigabyte aside for threads never used here
