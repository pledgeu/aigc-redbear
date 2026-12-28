"""Stop a rejected Canvas intent without disturbing an accepted or newer run."""
from copy import deepcopy


def rejected_node(node, request_key, message):
    if not request_key or (node.get('data') or {}).get('generationRequestKey') != request_key:
        return None
    if any(container.get(key) for container in (node, node.get('outputs') or {}, node.get('data') or {})
           for key in ('taskId', 'task_id', 'generation_task_id')):
        return None
    result = deepcopy(node)
    result.update(status='failed', error=message)
    data = result.setdefault('data', {})
    for key in ('generationRequestKey', 'generationRequestedAt', 'generationStartedAt',
                'generationSubmissionStartedAt', 'generationRecoveryAttempt', 'generationProgress',
                'generationQueueWaitSeconds', 'generationPrompt', 'generationAppliedKey', 'submittedAt'):
        data.pop(key, None)
    data['generationStage'] = 'submission_rejected'
    return result
