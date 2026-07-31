import re
from typing import List, Dict, Any

class RecursiveCharacterTextSplitter:
    """
    Splits text recursively by trying a list of separators in order.
    Aims to keep chunks under `chunk_size` characters while maintaining `chunk_overlap`.
    """
    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        separators: List[str] = None
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators or ["\n\n", "\n", ". ", "? ", "! ", " ", ""]

    def split_text(self, text: str) -> List[str]:
        if not text or not text.strip():
            return []
        return self._split_text(text, self.separators)

    def _split_text(self, text: str, separators: List[str]) -> List[str]:
        # If text is already small enough, return it as a single chunk
        if len(text) <= self.chunk_size:
            return [text]

        # Choose the first separator that splits the text
        separator = separators[-1] if separators else ""
        new_separators = []
        for i, sep in enumerate(separators):
            if sep == "":
                separator = sep
                new_separators = separators[i + 1:]
                break
            if sep in text:
                separator = sep
                new_separators = separators[i + 1:]
                break

        # Split the text by the selected separator
        if separator != "":
            splits = text.split(separator)
        else:
            splits = list(text)

        # Merge splits into chunks of appropriate sizes
        chunks = []
        current_chunk = []
        current_length = 0

        for split in splits:
            split_len = len(split)
            
            # If a single split is larger than chunk_size, split it recursively with remaining separators
            if split_len > self.chunk_size:
                if current_chunk:
                    chunks.append(separator.join(current_chunk))
                    current_chunk = []
                    current_length = 0
                
                # Recursively split the oversized chunk
                recursed_splits = self._split_text(split, new_separators)
                chunks.extend(recursed_splits)
            else:
                # If adding this split exceeds chunk_size, save the current chunk
                separator_len = len(separator) if current_chunk else 0
                if current_length + separator_len + split_len > self.chunk_size:
                    if current_chunk:
                        chunks.append(separator.join(current_chunk))
                    
                    # Keep track of overlap
                    overlap_chunk = []
                    overlap_len = 0
                    for prev_split in reversed(current_chunk):
                        prev_sep_len = len(separator) if overlap_chunk else 0
                        if overlap_len + prev_sep_len + len(prev_split) <= self.chunk_overlap:
                            overlap_chunk.insert(0, prev_split)
                            overlap_len += prev_sep_len + len(prev_split)
                        else:
                            break
                    
                    current_chunk = overlap_chunk
                    current_length = overlap_len
                
                current_chunk.append(split)
                current_length += (len(separator) if len(current_chunk) > 1 else 0) + split_len

        if current_chunk:
            chunks.append(separator.join(current_chunk))

        # Filter out empty chunks and strip whitespaces
        return [c.strip() for c in chunks if c.strip()]


def chunk_document_text(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50
) -> List[Dict[str, Any]]:
    """
    Chunks raw document text and returns chunks with metadata mapping their offsets and indices.
    """
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks = splitter.split_text(text)
    
    chunked_results = []
    for idx, chunk in enumerate(chunks):
        # Find start and end char offsets of this chunk in the original text (best-effort)
        # Note: overlapping matches are handled sequentially
        start_char = 0
        if idx > 0:
            prev_end = chunked_results[idx - 1]["end_char"]
            # Look forward from previous chunk end (allowing for overlap)
            search_start = max(0, prev_end - chunk_overlap - 10)
            match_idx = text.find(chunk, search_start)
            if match_idx != -1:
                start_char = match_idx
            else:
                start_char = text.find(chunk)
                if start_char == -1:
                    start_char = 0
        else:
            match_idx = text.find(chunk)
            if match_idx != -1:
                start_char = match_idx

        end_char = start_char + len(chunk)

        chunked_results.append({
            "chunk_index": idx,
            "text": chunk,
            "start_char": start_char,
            "end_char": end_char
        })
        
    return chunked_results
