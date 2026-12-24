from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command, interrupt

from app.guardrails.instances import output_gaurdrail
from app.prompts.clarifying_questions.v1 import CLARIFYING_QUESTIONS_SYSTEM_PROMPT, FOLLOWUP_ASSESSMENT_SYSTEM_PROMPT
from app.schema.clarification import ClarificationAssessment, ClarifyingQuestions
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.llm_factory import build_llm
from app.utils.timing import timed_node

llm = build_llm(num_predict=512,repeat_penalty=1.1)

questions_prompt = ChatPromptTemplate.from_messages([
    ("system", CLARIFYING_QUESTIONS_SYSTEM_PROMPT),
    ("human",
     "Product prompt: \"{user_query}\"\n\nGenerate the clarifying questions."),
])
questions_chain = questions_prompt | llm.with_structured_output(ClarifyingQuestions)

assessment_prompt = ChatPromptTemplate.from_messages([
    ("system", FOLLOWUP_ASSESSMENT_SYSTEM_PROMPT),
    ("human",
     "Product prompt: \"{user_query}\"\n\nUser's answers so far:\n{answers}\n\nAssess if follow-up is needed."),
])
assessment_chain = assessment_prompt | llm.with_structured_output(ClarificationAssessment)
MAX_CLARIFICATION_ROUNDS = 3

def _validate(output,schema):
    result = output_gaurdrail.validate(output,schema)
    if not result.passed:
        raise ValueError(f"Invalid {schema.__name__}: {result.errors}")
    return result.validated_output

@timed_node("clarifying_questions_agent")
@catch_agent_errors("clarifying_questions_agent")
async def clarifying_questions_agent(state: DesignState):
    rounds = state['clarification_rounds']
    answers = state["user_clarifications"] or {}
    pending = state["pending_questions"] or {}

    if pending:
        new_answers = interrupt({
            "message": (
                "A few questions before I start the design:" if rounds == 0
                else "Just a couple follow-ups to make sure I get this right:"
            ),
            "questions": pending,
        })
        return Command(
            goto="clarifying_questions_agent",
            update={
                "user_clarifications": {**answers, **new_answers},
                "clarification_rounds": rounds + 1,
                "pending_questions": None,
            },
        )

    questions = []
    if rounds == 0 :
        generated = _validate(
            await questions_chain.ainvoke({"user_query": state["user_query"]}),
            ClarifyingQuestions,
        )
        questions = generated.questions

    elif rounds < MAX_CLARIFICATION_ROUNDS:
        assessment = _validate(
            await assessment_chain.ainvoke({
                "user_query": state["user_query"],
                "answers": answers,
            }),
            ClarificationAssessment,
        )
        if assessment.needs_followup:
            questions = assessment.followup_questions

    if questions:
        return Command(
            goto="clarifying_questions_agent",
            update={"pending_questions": questions},
        )

    return Command(goto="supervisor", update={"user_clarifications": answers})


