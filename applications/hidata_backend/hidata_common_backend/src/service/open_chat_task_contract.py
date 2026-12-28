"""Bridge public chat operations to the task fields of each supported release."""
from ..model.generation_model import GenerateTask

PRODUCTION_TASK = any(field.name == 'task_no' for field in GenerateTask._meta.fields)
NUMBER_FIELD = 'task_no' if PRODUCTION_TASK else 'task_id'
JOB_FIELD = 'provider_result_snapshot' if PRODUCTION_TASK else 'result_summary'
JOB_KEY = '_provider_route' if PRODUCTION_TASK else '_provider_job'


def number(task):
    return getattr(task, NUMBER_FIELD)


def job(task):
    return (getattr(task, JOB_FIELD) or {}).get(JOB_KEY) or {}


def set_job(task, value):
    setattr(task, JOB_FIELD, {**(getattr(task, JOB_FIELD) or {}), JOB_KEY: value})
