# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Offline application EULA, About dialog, and third-party open-source notices."""
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPlainTextEdit, QDialogButtonBox, QComboBox
from otb_chess.services.settings import APP_DIR
from otb_chess.version import __version__


def licence_documents(root=APP_DIR):
    """Collect EULA and all offline third-party notices stored beside assets and engines."""
    paths = [
        root / name
        for name in (
            'EULA.txt',
            'COPYRIGHT.md',
            'THIRD_PARTY_LICENSES.md',
            'THIRD_PARTY_NOTICES.md',
        )
        if (root / name).is_file()
    ]
    if (root / 'build-info.json').is_file():
        paths.append(root / 'build-info.json')
    for folder in ('licenses', 'assets', 'books', 'engines'):
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob('*')):
            if path.is_file() and (
                folder == 'licenses'
                or any(word in path.name.lower() for word in ('license', 'licence', 'copying', 'copyright', 'notice'))
                or path.name == 'AUTHORS'
            ):
                paths.append(path)
    return paths


def show_licenses(parent, initial='THIRD_PARTY_LICENSES.md'):
    dialog = QDialog(parent)
    dialog.setObjectName('openSourceLicencesDialog')
    dialog.setWindowTitle('Open Source Licences')
    dialog.resize(740, 540)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('End User Licence Agreement and third-party open-source notices stored with this installation.'))
    selector = QComboBox()
    selector.setAccessibleName('Licence document')
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setAccessibleName('Licence text')
    for path in licence_documents():
        selector.addItem(path.relative_to(APP_DIR).as_posix(), path)

    def display(index):
        path = selector.itemData(index)
        if path is None:
            text.setPlainText('No licence documents available.')
            return
        try:
            content = path.read_bytes()
            try:
                document = content.decode('utf-8-sig')
            except UnicodeDecodeError:
                # Retained OpenJPEG notice uses Latin-1; preserve original bytes.
                document = content.decode('latin-1')
            text.setPlainText(document)
        except (OSError, UnicodeError) as exc:
            text.setPlainText(f'Document unavailable: {path.name}\n{exc}')

    selector.currentIndexChanged.connect(display)
    selector.setCurrentIndex(max(0, selector.findText(initial)))
    display(selector.currentIndex())
    layout.addWidget(selector)
    layout.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()
    dialog.deleteLater()


def show_about(parent, *, licence_status: str | None = None):
    dialog = QDialog(parent)
    dialog.setObjectName('aboutDialog')
    dialog.setWindowTitle('About OTBMaster3D')
    status_text = licence_status or 'Evaluation / Unactivated'
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(
        f'OTBMaster3D\nVersion {__version__}\n\n'
        'Copyright (C) 2026 nork79. All rights reserved.\n'
        f'Licence status: {status_text}\n'
        'Commercial proprietary software — see EULA.txt.\n\n'
        'Uses Qt, PySide6 and Shiboken6 under GNU LGPL version 3.\n'
        'Copyright The Qt Company Ltd. and contributors.\n'
        'Optional bundled UCI engines (Stockfish 19, Fairy-Stockfish 14,\n'
        'Rodent IV) are separate standalone GNU GPLv3 programs.\n\n'
        'Third-party notices: Help > Open Source Licences.'
    ))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    for title, action in (
        ('End User Licence (EULA)', lambda: show_licenses(dialog, 'EULA.txt')),
        ('Open Source Licences', lambda: show_licenses(dialog, 'THIRD_PARTY_LICENSES.md')),
        ('GPLv3 Engine Notices', lambda: show_licenses(dialog, 'engines/GPL_ENGINES_NOTICE.md')),
    ):
        buttons.addButton(title, QDialogButtonBox.ButtonRole.ActionRole).clicked.connect(action)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()
    dialog.deleteLater()
