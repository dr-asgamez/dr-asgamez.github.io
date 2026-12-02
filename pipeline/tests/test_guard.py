"""Garde horaire : mercredi 6h30 heure de Paris, été comme hiver, sans double exécution."""
from datetime import datetime, timezone

from veille.guard import decide, marker_path

TZ = "Europe/Paris"


def utc(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


def run(now, tmp_path, event="schedule"):
    return decide(event, now, TZ, weekday=2, target_hour=6, tolerance_hours=1, data_dir=tmp_path)[0]


def test_winter_only_0530_utc_trigger_passes(tmp_path):
    # Mercredi 18/11/2026 (UTC+1) : 04:30 UTC = 05:30 Paris (refusé), 05:30 UTC = 06:30 Paris (accepté)
    assert run(utc(2026, 11, 18, 4, 30), tmp_path) is False
    assert run(utc(2026, 11, 18, 5, 30), tmp_path) is True


def test_summer_0430_utc_trigger_passes(tmp_path):
    # Mercredi 01/07/2026 (UTC+2) : 04:30 UTC = 06:30 Paris
    assert run(utc(2026, 7, 1, 4, 30), tmp_path) is True


def test_summer_second_trigger_blocked_by_marker(tmp_path):
    first = utc(2026, 7, 1, 4, 30)
    path = marker_path(first, TZ, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    # 05:30 UTC = 07:30 Paris : dans la fenêtre, mais déjà exécuté ce jour
    assert run(utc(2026, 7, 1, 5, 30), tmp_path) is False


def test_late_github_trigger_within_tolerance(tmp_path):
    # Retard de 1h20 en hiver : 06:50 UTC = 07:50 Paris -> encore accepté
    assert run(utc(2026, 11, 18, 6, 50), tmp_path) is True
    # Au-delà : 07:10 UTC = 08:10 Paris -> refusé
    assert run(utc(2026, 11, 18, 7, 10), tmp_path) is False


def test_wrong_day_refused(tmp_path):
    assert run(utc(2026, 11, 17, 5, 30), tmp_path) is False   # mardi


def test_dst_transition_weeks(tmp_path):
    # Passage à l'heure d'été le dimanche 29/03/2026 ; mercredis encadrants
    assert run(utc(2026, 3, 25, 5, 30), tmp_path) is True    # hiver : 06:30
    assert run(utc(2026, 4, 1, 4, 30), tmp_path) is True     # été : 06:30
    # Retour à l'heure d'hiver le dimanche 25/10/2026
    assert run(utc(2026, 10, 21, 4, 30), tmp_path) is True   # été
    assert run(utc(2026, 10, 28, 5, 30), tmp_path) is True   # hiver


def test_manual_dispatch_always_runs(tmp_path):
    assert run(utc(2026, 11, 17, 15, 0), tmp_path, event="workflow_dispatch") is True
