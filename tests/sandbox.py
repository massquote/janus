"""A throwaway window for testing Janus's actions. Never test input on real apps.

    uv run python tests/sandbox.py

Holds a text field, a multi-line box, a button, a checkbox and a list. Closing it never asks
to save. Its title is unique ("Janus Sandbox <pid>") so tests can't confuse it with a real window.
"""

import os
import sys

from PySide6.QtWidgets import (QApplication, QCheckBox, QLabel, QLineEdit, QListWidget,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

app = QApplication(sys.argv)
win = QWidget()
win.setWindowTitle(f"Janus Sandbox {os.getpid()}")
win.resize(520, 460)

name = QLineEdit()
name.setAccessibleName("Name")
notes = QPlainTextEdit()
notes.setAccessibleName("Notes")
status = QLabel("Status: waiting")  # its UIA name is its text, so tests can read it
hello = QPushButton("Say hello")
hello.clicked.connect(lambda: status.setText(f"Status: hello {name.text() or 'nobody'}"))
check = QCheckBox("Enable feature")
check.toggled.connect(lambda on: status.setText(f"Status: feature {'on' if on else 'off'}"))
items = QListWidget()
items.setAccessibleName("Fruits")
items.addItems(["Apple", "Banana", "Cherry"])
items.currentTextChanged.connect(lambda t: status.setText(f"Status: picked {t}"))

buy = QPushButton("Buy 0.10 (test)")  # a fake trading button for tests/guard_test.py
buy.clicked.connect(lambda: status.setText("Status: BUY WAS CLICKED"))

lay = QVBoxLayout(win)
for w in (QLabel("Name"), name, QLabel("Notes"), notes, hello, check, items, buy, status):
    lay.addWidget(w)
win.show()
sys.exit(app.exec())
