"""Early warning system: Phase 1 data foundation.

Turns the collected datasets (PIHPS food prices and the BI SPIP payment
series) into one clean, validated, regularly spaced and log-transformed
table under ``EarlyWarning/data/``.  ``Dataset/`` is only ever read.

Pipeline, one module per step::

    inventory -> load -> calendar -> validate -> transform

Run it with ``python -m ews.run`` from the ``EarlyWarning`` folder.

On top of it, ``ews.summary`` lists what stands out in the latest data
(trends, possible new regimes, outliers) and ``ews.ai_summary`` writes a short
text from those rows; both write to ``EarlyWarning/data/summary/``, which the
dashboard's summary page reads.
"""
