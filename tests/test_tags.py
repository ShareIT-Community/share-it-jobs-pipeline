import pytest

from pipeline.tags import seniority_of, stack_of


@pytest.mark.parametrize(
    "texts,expected",
    [
        (["Junior/Semi-Senior Back-End Engineer (.NET)"], "junior"),  # the lowest level wins
        (["Desarrollador Jr. Python"], "junior"),
        (["Trainee Data Analyst"], "trainee"),
        (["Software Engineering Intern"], "trainee"),
        (["Graduate Developer"], "trainee"),
        (["Backend Developer", "Sin experiencia"], "trainee"),
        (["Backend Developer", "Semi Senior"], "semi_senior"),
        (["Mid-level Frontend Developer"], "semi_senior"),
        (["Sr. Data Scientist"], "senior"),
        (["Tech Lead"], "senior"),
        (["Principal Engineer", "Expert"], "senior"),
        (["Internal Tools Engineer"], None),  # "intern" only as a whole word
        (["Software Engineer II"], None),
    ],
)
def test_seniority_from_the_first_text_that_names_one(texts, expected):
    assert seniority_of(*texts) == expected


def test_structured_seniority_wins_over_the_title():
    # Get on Board passes its own seniority first: "Senior .NET Engineer" posted as Semi Senior.
    assert seniority_of("Semi Senior", "Senior .NET Engineer") == "semi_senior"


def test_stack_from_title_description_and_tags():
    stack = stack_of(
        title="Full-Stack Developer: React & Node.js",
        text="We use TypeScript, PostgreSQL and AWS. Experience with Spark is a plus. C# nice.",
        tags=["Docker", "CI/CD"],
    )

    assert stack == ["TypeScript", "Node.js", "React", "C#", "PostgreSQL", "AWS", "Docker", "Spark"]


def test_stack_matches_whole_names_only():
    stack = stack_of(
        title="JavaScript Developer",
        text="NoSQL and PostgreSQL. Visit www.acme.net. We react quickly and go live fast.",
        tags=[],
    )

    assert stack == ["JavaScript", "PostgreSQL"]  # not Java, SQL, .NET, React or Go


def test_go_and_c_count_only_in_title_or_tags():
    assert stack_of(title="Senior Go Engineer", text="", tags=["C", "C++"]) == ["Go", "C", "C++"]
    assert stack_of(title="Backend", text="Go beyond. Plan C.", tags=[]) == []


def test_stack_keeps_at_most_20_technologies():
    # The backend accepts at most 20; a longer list would make the offer fail with 422.
    text = "Python JavaScript TypeScript Node.js Angular Java Kotlin PHP Laravel Ruby Rails Django "
    text += "FastAPI Flutter SQL MySQL Redis AWS Azure Docker Kafka Linux Figma"
    assert len(stack_of("Developer", text, [])) == 20
