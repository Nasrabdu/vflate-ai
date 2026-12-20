"""Vflate PDF Studio backend package."""
import os

# Prevent transformers from importing legacy global TensorFlow (we run pure PyTorch CUDA).
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")
os.environ.setdefault("USE_TORCH", "1")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
