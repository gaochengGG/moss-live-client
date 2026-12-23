from dataclasses import dataclass


@dataclass
class AudioChunk:
    audio: bytes
    response_id: str
    chunk_id: str
