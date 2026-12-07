# Worker

The :Worker claims the runs queued for it (`src/chatddx/store/queue.py:Queue.claim`) and works each :Job on a thread of
its own: it sends or resumes the run through its owner's bench, then scores it when asked, scorer by scorer
(`src/chatddx/worker/worker.py:Worker`). It runs as `chatddx worker`, or in `chatddx run` beside the portal, with up to
`src/chatddx/settings.py:WORKER_JOBS` jobs and no more at an endpoint than its capacity, which is none while the
endpoint is :Offline (endpoint), so that a job queued for a model its host swapped out waits till it is back
(`src/chatddx/worker/worker.py:Worker._capacity`). Stopped, it ends its runs after the items under way, and queues them
again; at `src/chatddx/settings.py:WORKER_DEADLINE`, or stopped again, it hangs up the items still under way, recording
none, and cuts its scorings short. `chatddx worker` is killed when stopped a third time.

What a run's items and judges say as they stream is published over the store's notifications for the API to follow
(`src/chatddx/worker/publish.py:Publisher`), and is sensitive, as the responses are.
