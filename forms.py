from flask_wtf import FlaskForm
from wtforms import StringField, TextAreaField, SubmitField, HiddenField
from wtforms.validators import DataRequired, Optional, Length

class CatalogForm(FlaskForm):
    name = StringField('Название', validators=[DataRequired(message="Название обязательно"), Length(max=255)])
    slug = StringField('Slug', validators=[Optional(), Length(max=120)])
    description = TextAreaField('Описание', validators=[Optional()])
    submit = SubmitField('Сохранить')

class CatalogValueForm(FlaskForm):
    name = StringField('Название', validators=[DataRequired(message="Название обязательно"), Length(max=500)])
    short_name = StringField('Короткое имя', validators=[Optional(), Length(max=500)])
    params = StringField('Params (JSON)', validators=[Optional()])
    submit = SubmitField('Сохранить')