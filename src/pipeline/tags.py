"""Seniority and stack detected from an offer's own fields (rules, no LLM)."""

import re
from typing import Literal

Seniority = Literal["trainee", "junior", "semi_senior", "senior"]

# Checked in this order, so "Junior/Semi-Senior" is junior: the lowest level named wins.
_SENIORITY: list[tuple[Seniority, re.Pattern[str]]] = [
    (
        "trainee",
        re.compile(
            r"\btrainee\b|\bintern(ship)?\b|\bpasant|sin experiencia|\bgraduate\b|entry.level",
            re.I,
        ),
    ),
    ("junior", re.compile(r"\bjunior\b|\bjr\b", re.I)),
    ("semi_senior", re.compile(r"semi.?senior|\bssr\b|\bmid\b", re.I)),
    (
        "senior",
        re.compile(
            r"\bsenior\b|\bsr\b|\bstaff\b|\bprincipal\b|\blead\b|\bexpert\b|\bhead of\b", re.I
        ),
    ),
]


def seniority_of(*texts: str) -> Seniority | None:
    """The level named by the first text that names one (pass structured fields first)."""
    for text in texts:
        for level, pattern in _SENIORITY:
            if pattern.search(text):
                return level
    return None


def _tech(pattern: str, case_sensitive: bool = False) -> re.Pattern[str]:
    # Whole names: "Java" is not in "JavaScript", "SQL" not in "PostgreSQL", "C" not in "C++".
    return re.compile(rf"(?<![\w.#+]){pattern}(?![\w#+])", 0 if case_sensitive else re.I)


# Output order. Words that are also English get case_sensitive ("react to", "spark interest").
_STACK: list[tuple[str, re.Pattern[str], bool]] = [
    ("Python", _tech("python"), False),
    ("JavaScript", _tech("javascript"), False),
    ("TypeScript", _tech("typescript"), False),
    ("Node.js", _tech(r"node(\.?js)?"), False),
    ("React", _tech("React(JS|\\.js)?", case_sensitive=True), False),
    ("React Native", _tech("react native"), False),
    ("Angular", _tech("angular"), False),
    ("Vue", _tech(r"vue(\.?js)?"), False),
    ("Next.js", _tech(r"next\.?js"), False),
    ("Java", _tech("java"), False),
    ("Spring", _tech("Spring", case_sensitive=True), False),
    ("Kotlin", _tech("kotlin"), False),
    ("Swift", _tech("Swift", case_sensitive=True), False),
    ("Rust", _tech("Rust", case_sensitive=True), False),
    # True: too common as plain words ("go live", "plan C") to look for in a description.
    ("Go", _tech("Go|Golang", case_sensitive=True), True),
    ("C", _tech("C", case_sensitive=True), True),
    ("C++", _tech(r"c\+\+"), False),
    ("C#", _tech("c#"), False),
    (".NET", re.compile(r"(?<![\w/])\.net\b|\basp\.net\b|\bdotnet\b", re.I), False),
    ("PHP", _tech("php"), False),
    ("Laravel", _tech("laravel"), False),
    ("Ruby", _tech("ruby"), False),
    ("Rails", _tech("rails"), False),
    ("Django", _tech("django"), False),
    ("FastAPI", _tech("fastapi"), False),
    ("Flutter", _tech("flutter"), False),
    ("SQL", _tech("sql"), False),
    ("PostgreSQL", _tech("postgres(ql)?"), False),
    ("MySQL", _tech("mysql"), False),
    ("MongoDB", _tech("mongo(db)?"), False),
    ("Redis", _tech("redis"), False),
    ("AWS", _tech("aws"), False),
    ("Azure", _tech("azure"), False),
    ("GCP", _tech("gcp|google cloud( platform)?"), False),
    ("Docker", _tech("docker"), False),
    ("Kubernetes", _tech("kubernetes|k8s"), False),
    ("Terraform", _tech("terraform"), False),
    ("Spark", _tech("(Apache )?Spark|PySpark", case_sensitive=True), False),
    ("Airflow", _tech("airflow"), False),
    ("Databricks", _tech("databricks"), False),
    ("Snowflake", _tech("Snowflake", case_sensitive=True), False),
    ("Kafka", _tech("kafka"), False),
    ("Power BI", _tech(r"power ?bi"), False),
    ("Tableau", _tech("tableau"), False),
    ("Pandas", _tech("pandas"), False),
    ("PyTorch", _tech("pytorch"), False),
    ("TensorFlow", _tech("tensorflow"), False),
    ("Figma", _tech("figma"), False),
    ("Selenium", _tech("selenium"), False),
    ("Cypress", _tech("cypress"), False),
    ("Linux", _tech("linux"), False),
]


MAX_STACK = 20  # the backend rejects a longer stack


def stack_of(title: str, text: str, tags: list[str]) -> list[str]:
    """Known technologies named in the offer, in a fixed order, at most MAX_STACK."""
    short = " | ".join([title, *tags])
    return [
        name
        for name, pattern, title_and_tags_only in _STACK
        if pattern.search(short if title_and_tags_only else f"{short} | {text}")
    ][:MAX_STACK]
