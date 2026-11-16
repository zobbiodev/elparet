# Scritta a mano: indici su reporting_taskreport (tabella di eScriptorium, che non si modifica).
#
# Misura del 16/11/2026: 601.916 scansioni sequenziali e 238 miliardi di righe lette su 811.000 righe, perché
# eScriptorium cerca il report per task_id a ogni avvio e fine di task (apps/reporting/tasks.py) e task_id non
# aveva indice. Gli altri indici servono al piè di pagina (stato.py), a priorita.accoda e a chiudi_orfani.
#
# CONCURRENTLY non blocca la tabella ma non può stare in una transazione: atomic = False.

from django.db import migrations

INDICI = [
    ('tr_task_id', 'ON reporting_taskreport (task_id)'),
    ('tr_user_state_queued', 'ON reporting_taskreport (user_id, workflow_state, queued_at)'),
    ('tr_attivi', 'ON reporting_taskreport (workflow_state, method, document_part_id) WHERE workflow_state IN (0, 1)'),
    ('tr_method_done', 'ON reporting_taskreport (method, workflow_state, done_at DESC)'),
]


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('reporting', '0010_taskgroup_collection_taskreport_collection_and_more'),
        ('goocr_claude', '0010_run_indice'),
    ]

    operations = [
        migrations.RunSQL(
            sql=f'CREATE INDEX CONCURRENTLY IF NOT EXISTS {nome} {corpo}',
            reverse_sql=f'DROP INDEX CONCURRENTLY IF EXISTS {nome}',
        )
        for nome, corpo in INDICI
    ]
