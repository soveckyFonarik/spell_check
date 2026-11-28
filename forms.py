from flask_wtf import FlaskForm
from wtforms import StringField, TextAreaField, SubmitField, HiddenField, DateField
from wtforms.validators import DataRequired, Optional, Length

class CatalogForm(FlaskForm):
    name = StringField('Название', validators=[DataRequired(message="Название обязательно"), Length(max=255)])
    description = TextAreaField('Описание', validators=[Optional()])
    submit = SubmitField('Сохранить')

class CatalogValueForm(FlaskForm):
    name = StringField('Название', validators=[DataRequired(message="Название обязательно"), Length(max=500)])
    short_name = StringField('Короткое имя', validators=[Optional(), Length(max=500)])
    params = StringField('Params (JSON)', validators=[Optional()])
    post = StringField('Должность', validators=[Optional(), Length(max=500)])
    department = StringField('Подразделение', validators=[Optional(), Length(max=500)])
    employment_start = DateField('Работает с', validators=[Optional()], format='%Y-%m-%d')
    employment_end = DateField('Работает по', validators=[Optional()], format='%Y-%m-%d')
    submit = SubmitField('Сохранить')

class ContractExecutorPeriodForm(FlaskForm):
    unavailable_from = DateField(
        'Недоступен с',
        validators=[DataRequired(message="Укажите дату начала")],
        format='%Y-%m-%d',
    )
    unavailable_to = DateField(
        'Недоступен по',
        validators=[DataRequired(message="Укажите дату окончания")],
        format='%Y-%m-%d',
    )
    submit = SubmitField('Добавить период')