"""Ordnerauswahl und Aufnahmezeilen aus den Lights einer Beobachtungsrückmeldung (Fragmente).

Routes::

    GET  /feedback/lights_folders  lights_folders()  -> _lights_folders.html (HTMX)
    GET  /feedback/lights_rows     lights_rows()     -> _lights_rows.html (Fragment)
"""
from datetime import date

from flask import render_template, request
from flask_login import login_required

from webapp import db
from webapp.model.db import Telescope
from webapp.orders import orders
from webapp.orders.constants import USER_ROLE_USER
from webapp.orders.lights_rows import summarize_lights
from webapp.orders.lights_storage import (
    LightsStorageError, list_folder, normalize_path, telescope_in_path)
from webapp.orders.orderform import filterset_query
from webapp.users.utils import role_required


@orders.route('/feedback/lights_folders', methods=['GET'])
@login_required
@role_required(USER_ROLE_USER)
def lights_folders():
    """Unterordner eines Lights-Ordners anzeigen; Pfad relativ zum Share-Wurzelordner."""
    error = None
    listing = None
    try:
        path = normalize_path(request.args.get('path', ''))
        listing = list_folder(path)
    except LightsStorageError as exc:
        error = str(exc)
        try:
            path = normalize_path(request.args.get('path', ''))
        except LightsStorageError:
            path = ''

    parts = path.split('/') if path else []
    breadcrumbs = [('/'.join(parts[:i + 1]), part) for i, part in enumerate(parts)]
    parent = '/'.join(parts[:-1]) if parts else None

    return render_template(
        '_lights_folders.html',
        path=path,
        listing=listing,
        error=error,
        breadcrumbs=breadcrumbs,
        parent=parent,
    )


@orders.route('/feedback/lights_rows', methods=['GET'])
@login_required
@role_required(USER_ROLE_USER)
def lights_rows():
    """Preview the exposure rows counted from the file names of a lights folder.

    Query parameters: ``telescope_id`` of the block, ``night`` (date of the
    feedback, YYYY-MM-DD) and ``path`` (relative to the root of the share). If
    the folder does not belong to the telescope, the preview shows a message;
    the telescope itself is never changed. Nothing is saved.

    Returns
    -------
    str
        Rendered ``_lights_rows.html`` with the rows or a message why there are none.
    """
    telescope = db.session.get(Telescope, request.args.get('telescope_id', default=0, type=int))
    night = request.args.get('night', default=None, type=date.fromisoformat)
    path = request.args.get('path', default='', type=str)
    summary, error = None, None
    try:
        summary = summarize_lights(path, filterset_query(telescope.id) if telescope else [], night)
    except LightsStorageError as exc:
        error = str(exc)  # Meldung ist für Benutzer gedacht
    other_telescope = bool(summary and telescope and not telescope_in_path(telescope, summary.path))
    return render_template('_lights_rows.html', summary=summary, night=night, telescope=telescope,
                           other_telescope=other_telescope, error=error)
