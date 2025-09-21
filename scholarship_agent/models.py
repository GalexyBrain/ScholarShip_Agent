from __future__ import annotations
from typing import List, Optional
from pydantic import BaseModel, Field, HttpUrl

class Requirements(BaseModel):
    documents: Optional[List[str]] = None
    gpa_or_marks: Optional[str] = None
    income_limit: Optional[str] = None
    application_portal: Optional[HttpUrl] = None

class Scholarship(BaseModel):
    name: str
    provider: str
    amount: str
    description: str
    eligibility: str
    category: str
    level: str
    application_deadline: str
    official_website: HttpUrl
    requirements: Optional[Requirements] = None
