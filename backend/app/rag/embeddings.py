import logging
import hashlib
import math
import re
import requests
from typing import List, Optional
from ..config import settings

logger = logging.getLogger(__name__)

def get_local_embedding(text: str, dimensions: int = 384) -> List[float]:
    """
    Generates a deterministic pseudo-semantic text embedding of a given dimension 
    using word hashing and character-level distributions.
    This provides a zero-dependency fallback that is fully reproducible.
    """
    if not text or not text.strip():
        return [0.0] * dimensions
        
    words = re.findall(r'[a-zA-Z0-9]+', text.lower())
    vector = [0.0] * dimensions
    
    # 1. Base character distribution contribution
    for i, char in enumerate(text.lower()[:1000]): # Limit character scan to prevent excessive loops
        val = ord(char)
        idx = (val + i) % dimensions
        vector[idx] += 1.0
        
    # 2. Word-level hashing contribution
    for i, word in enumerate(words):
        # Generate hash of word
        h = int(hashlib.sha256(word.encode('utf-8')).hexdigest(), 16)
        idx = h % dimensions
        # Add word position/importance weight
        weight = 1.0 / (math.log(i + 2))
        vector[idx] += weight
        
    # Normalize the vector to unit length
    magnitude = math.sqrt(sum(v * v for v in vector))
    if magnitude > 0:
        vector = [v / magnitude for v in vector]
    else:
        vector = [0.0] * dimensions
        vector[0] = 1.0  # Safe fallback unit vector
        
    return vector


def get_embedding(text: str, dimensions: int = 384) -> List[float]:
    """
    Generate text embeddings using external APIs (Gemini or OpenAI) if configured.
    Falls back to a deterministic local hash-based vector representation.
    """
    cleaned_text = text.strip() if text else ""
    if not cleaned_text:
        return [0.0] * dimensions

    # Case A: Google Gemini API
    if settings.GEMINI_API_KEY:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/text-embedding-004:embedContent?key={settings.GEMINI_API_KEY}"
        headers = {"Content-Type": "application/json"}
        payload_data = {
            "model": "models/text-embedding-004",
            "content": {
                "parts": [{"text": cleaned_text}]
            }
        }
        try:
            res = requests.post(url, json=payload_data, headers=headers, timeout=15)
            if res.status_code == 200:
                result = res.json()
                embedding = result["embedding"]["values"]
                # Adjust dimensions if necessary
                if len(embedding) > dimensions:
                    embedding = embedding[:dimensions]
                elif len(embedding) < dimensions:
                    embedding += [0.0] * (dimensions - len(embedding))
                return embedding
            else:
                logger.error(f"Gemini Embeddings API returned error: {res.text}")
        except Exception as e:
            logger.error(f"Error calling Gemini Embeddings API: {e}")

    # Case B: OpenAI API
    if settings.OPENAI_API_KEY:
        url = "https://api.openai.com/v1/embeddings"
        headers = {
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
            "Content-Type": "application/json"
        }
        payload_data = {
            "model": "text-embedding-3-small",
            "input": cleaned_text
        }
        try:
            res = requests.post(url, json=payload_data, headers=headers, timeout=15)
            if res.status_code == 200:
                result = res.json()
                embedding = result["data"][0]["embedding"]
                # Adjust dimensions if necessary
                if len(embedding) > dimensions:
                    embedding = embedding[:dimensions]
                elif len(embedding) < dimensions:
                    embedding += [0.0] * (dimensions - len(embedding))
                return embedding
            else:
                logger.error(f"OpenAI Embeddings API returned error: {res.text}")
        except Exception as e:
            logger.error(f"Error calling OpenAI Embeddings API: {e}")

    # Fallback to local pseudo-semantic embedding
    return get_local_embedding(cleaned_text, dimensions)


def cosine_similarity(v1: List[float], v2: List[float]) -> float:
    """
    Computes cosine similarity between two vectors.
    """
    if len(v1) != len(v2) or not v1:
        return 0.0
        
    dot_product = sum(a * b for a, b in zip(v1, v2))
    mag1 = math.sqrt(sum(a * a for a in v1))
    mag2 = math.sqrt(sum(b * b for b in v2))
    
    if mag1 == 0 or mag2 == 0:
        return 0.0
        
    return dot_product / (mag1 * mag2)
