python3.15 app.py 
Traceback (most recent call last):
  File "/Users/mikhail/Documents/programming/spell_check/app.py", line 6, in <module>
    from models import db
  File "/Users/mikhail/Documents/programming/spell_check/models.py", line 46, in <module>
    @event.listens_for(db.engine, "connect")
                       ^^^^^^^^^
  File "/Users/mikhail/Documents/programming/spell_check/.venv/lib/python3.15/site-packages/flask_sqlalchemy/extension.py", line 709, in engine
    return self.engines[None]
           ^^^^^^^^^^^^
  File "/Users/mikhail/Documents/programming/spell_check/.venv/lib/python3.15/site-packages/flask_sqlalchemy/extension.py", line 687, in engines
    app = current_app._get_current_object()  # type: ignore[attr-defined]
  File "/Users/mikhail/Documents/programming/spell_check/.venv/lib/python3.15/site-packages/werkzeug/local.py", line 519, in _get_current_object
    raise RuntimeError(unbound_message) from None
RuntimeError: Working outside of application context.

This typically means that you attempted to use functionality that needed
the current application. To solve this, set up an application context
with app.app_context(). See the documentation for more information.

# Убедитесь, что установлены Xcode Command Line Tools
xcode-select --install

# Установите C-компилятор и заголовки Python
brew install python@3.13   # если 3.15 слишком новый