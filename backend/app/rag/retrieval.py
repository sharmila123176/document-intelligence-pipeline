import logging
import re
from typing import List, Dict, Any, Optional
from sqlalchemy import or_
from sqlalchemy.orm import Session
from ..database import Document

logger = logging.getLogger(__name__)

def search_documents_in_db(
    db: Session,
    query: str,
    doc_type: Optional[str] = None,
    status: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Search documents by query keywords in raw_text or filename.
    Applies optional status and doc_type filters.
    Ranks results based on keyword match score.
    """
    if not query or not query.strip():
        return []

    # 1. Clean query, tokenize, and filter out stop words
    stop_words = {
        "what", "is", "the", "a", "an", "about", "for", "to", "in", "on", 
        "at", "with", "and", "or", "of", "from", "by", "this", "that", 
        "it", "how", "explain", "please", "can", "you", "show", "give", "me",
        "was", "were", "be", "been", "being", "have", "has", "had", "do", "does",
        "did", "doing", "done", "would", "should", "could", "will", "shall",
        "are", "am", "who", "whom", "whose", "which", "where", "when", "why",
        "here", "there", "all", "any", "both", "each", "few", "more", "most",
        "other", "some", "such", "than", "too", "very", "s", "t", "just", "now"
    }
    
    words = re.findall(r'[a-zA-Z0-9]+', query.lower())
    keywords = [w for w in words if w not in stop_words and len(w) > 1]
    
    # If no key search words remain after filtering, use the raw query terms
    if not keywords:
        keywords = [query.strip().lower()]

    # 2. Build base query
    db_query = db.query(Document)

    # Apply optional status filter
    if status and status.lower() != "all":
        db_query = db_query.filter(Document.status == status.lower())

    # Apply optional doc_type filter
    if doc_type and doc_type.lower() != "all":
        db_query = db_query.filter(Document.doc_type == doc_type.lower())

    # Build OR filter matching any keyword
    filters = []
    for kw in keywords:
        pattern = f"%{kw}%"
        filters.append(Document.raw_text.ilike(pattern))
        filters.append(Document.filename.ilike(pattern))
        
    db_query = db_query.filter(or_(*filters))

    # Fetch matching documents
    matched_docs = db_query.all()
    
    # Helper to check if a word is matched on boundaries (ignoring underscores/dashes/dots as word characters)
    def is_whole_word(kw: str, text: str) -> bool:
        pattern = rf"(?:^|[^a-zA-Z0-9]){re.escape(kw)}(?:$|[^a-zA-Z0-9])"
        return bool(re.search(pattern, text))
    
    # 3. Score and rank matched documents by keyword matches
    scored_docs = []
    for doc in matched_docs:
        raw_text_lower = (doc.raw_text or "").lower()
        filename_lower = (doc.filename or "").lower()
        
        score = 0
        has_valid_match = False
        for kw in keywords:
            # Check for boundary-aware word matches
            in_text_whole = is_whole_word(kw, raw_text_lower)
            in_file_whole = is_whole_word(kw, filename_lower)
            
            # Check for substring matches
            in_text_sub = kw in raw_text_lower
            in_file_sub = kw in filename_lower
            
            if len(kw) <= 3:
                # Require boundary-aware word match for very short keywords (like 'red')
                if in_text_whole:
                    score += 5
                    has_valid_match = True
                if in_file_whole:
                    score += 10
                    has_valid_match = True
            else:
                # For longer keywords, allow substring matches but reward whole-word matches heavily
                if in_text_whole:
                    score += 5
                    has_valid_match = True
                elif in_text_sub:
                    score += 1
                    has_valid_match = True
                    
                if in_file_whole:
                    score += 10
                    has_valid_match = True
                elif in_file_sub:
                    score += 2
                    has_valid_match = True
                    
        if has_valid_match:
            scored_docs.append((doc, score))
        
    # Sort by score descending, then by creation date descending
    scored_docs.sort(key=lambda x: (x[1], x[0].created_at), reverse=True)
    
    # 4. Format results
    results = []
    for doc, score in scored_docs:
        raw_text = doc.raw_text or ""
        snippet = ""

        # Build context snippet centered around the first matching keyword
        if raw_text:
            match_index = -1
            matched_kw = ""
            for kw in keywords:
                idx = raw_text.lower().find(kw)
                if idx != -1:
                    match_index = idx
                    matched_kw = kw
                    break
                    
            if match_index != -1:
                start = max(0, match_index - 80)
                end = min(len(raw_text), match_index + len(matched_kw) + 80)
                snippet = raw_text[start:end]
                if start > 0:
                    snippet = "..." + snippet
                if end < len(raw_text):
                    snippet = snippet + "..."
            else:
                snippet = raw_text[:150] + "..." if len(raw_text) > 150 else raw_text
        else:
            snippet = "No extracted text available for this document."

        results.append({
            "id": doc.id,
            "filename": doc.filename,
            "file_path": doc.file_path,
            "status": doc.status,
            "doc_type": doc.doc_type,
            "created_at": doc.created_at,
            "updated_at": doc.updated_at,
            "raw_text": doc.raw_text,
            "extracted_data": doc.extracted_data,
            "validation_errors": doc.validation_errors,
            "snippet": snippet
        })

    return results
