"""accept, redo, dispute, resolve, автоприёмка, выплата/возврат. Заглушка T01; пишут T14 и T24."""


def review_task(conn, *, task_id, decision, comment=None, actor="agent", actor_id, mandate_id=None,
                cfg=None) -> dict:
    """decision: accept | redo | dispute. Своя транзакция."""
    raise NotImplementedError
