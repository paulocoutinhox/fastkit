"""How well a row answers the term as it was typed, so the whole phrase outranks the pieces it was cut into."""

from sqlalchemy import Float, case, func, literal
from sqlalchemy.dialects.mysql import match as mysql_match
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ColumnElement

from helpers.database.search_helper import DICTIONARY, SearchHelper


class TextRank(ColumnElement):
    inherit_cache = False
    type = Float()

    def __init__(self, columns, phrase):
        self.columns = list(columns)
        self.phrase = phrase

    @staticmethod
    def compile_default(element, compiler, **kw):
        document = SearchHelper.document_of(element.columns)

        return compiler.process(case((document.ilike("%" + element.phrase + "%"), 1.0), else_=0.0), **kw)

    @staticmethod
    def compile_mysql(element, compiler, **kw):
        return compiler.process(mysql_match(*element.columns, against='"' + element.phrase + '"', in_boolean_mode=True), **kw)

    @staticmethod
    def compile_postgresql(element, compiler, **kw):
        document = func.to_tsvector(literal(DICTIONARY), SearchHelper.document_of(element.columns))

        return compiler.process(func.ts_rank(document, func.phraseto_tsquery(literal(DICTIONARY), element.phrase)), **kw)


compiles(TextRank)(TextRank.compile_default)
compiles(TextRank, "mysql")(TextRank.compile_mysql)
compiles(TextRank, "postgresql")(TextRank.compile_postgresql)
