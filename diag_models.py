"""
Diagnostic script: lists Gemini models available to this API key.
Prints model name and supported methods.
The API key is loaded from .env — never printed.
"""
import os, sys
sys.path.insert(0, ".")
from app.config import GOOGLE_API_KEY

import google.generativeai as genai

genai.configure(api_key=GOOGLE_API_KEY)

chat_models = []
embed_models = []

print("=== All available models ===")
for m in genai.list_models():
    methods = list(m.supported_generation_methods)
    tags = []
    if "generateContent" in methods:
        tags.append("CHAT")
        chat_models.append(m.name)
    if "embedContent" in methods:
        tags.append("EMBED")
        embed_models.append(m.name)
    if tags:
        print(f"  {m.name:50s}  [{', '.join(tags)}]")

print("\n=== Chat models (generateContent) ===")
for n in chat_models:
    print(f"  {n}")

print("\n=== Embedding models (embedContent) ===")
for n in embed_models:
    print(f"  {n}")
