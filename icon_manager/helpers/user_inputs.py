"""Reading an answer from the terminal.

The only place in the tool that calls ``input()``. The UserPrompt that wraps
these lives in ``interfaces/prompt.py``: this package is the bottom layer
and imports nothing from the project.
"""

EMPTY_LINE = ""
QUESTION_LINE = "========================================================================"
SEPARATION_LINE = "------------------------------------------------------------------------"


def ask_user(message: str, information: str | None = None, strip_quotation: bool = True) -> str:
    """Print the question, read the answer from stdin."""
    print(QUESTION_LINE)
    print(EMPTY_LINE)
    if information is not None:
        print(information)
        print(SEPARATION_LINE)
        print(EMPTY_LINE)
    answer = input(message)
    if strip_quotation:
        return answer.strip('"')
    print(EMPTY_LINE)
    print(QUESTION_LINE)
    return answer


def ask_user_for_path(message: str, information: str | None = None, strip_quotation: bool = True) -> str:
    return ask_user(message, information, strip_quotation)


def ask_user_yes_no_question(question: str, information: str | None = None, strip_quotation: bool = True) -> bool:
    answer = ask_user(question, information, strip_quotation)
    return answer in ("y", "Y", "j", "J")
