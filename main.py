from datetime import datetime
import bcrypt
from fastapi import FastAPI, Request, Form, Query, File, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import JSONResponse
from pathlib import Path
from google import genai
from google.genai import types
from cerebras.cloud.sdk import Cerebras
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from typing import Optional
from dotenv import load_dotenv

import json
import time
import uuid
import sqlite3
import os
import json
import psycopg2

app = FastAPI()

app.mount("/static", StaticFiles(directory="static"), name="static")

templates = Jinja2Templates(directory="templates")

initial_yyyymmdd =  '19900101'

# M_AI_Provider.ai_provider_id = provider code * 100 + sequence number
#   e.g. 101, 102, ... = Gemini models / 201, 202, ... = Cerebras models
AI_PROVIDER_ID_BLOCK = 100
AI_PROVIDER_GEMINI = 1
AI_PROVIDER_CEREBRAS = 2
DEFAULT_AI_PROVIDER = 201

class Question(BaseModel):
    syntax_id: str
    syntax: str
    japanese_sentence: str

class QuestionList(BaseModel):
    questions: list[Question]

class Validation(BaseModel):
    syntax_id: str
    is_correct: bool

class ValidationList(BaseModel):
    validations: list[Validation]

class Evaluation(BaseModel):
    result: int
    correct_answer: str
    explanation: str

class EvaluationList(BaseModel):
    evaluations: list[Evaluation]

class sessionData(BaseModel):
    session_id: str
    user_id: int
    current_start_id: int

class startData(BaseModel):
    session_id: str
    start_id: int
    start_date: str
    number_questions: int
    level_category: str
    level: str
    ai_provider: int

@app.get("/", response_class=HTMLResponse)
def login(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={}
    )

@app.get("/edit_user", response_class=HTMLResponse)
def edit_user(
    request: Request,
    mode: str = Query("create")
):
    
    if mode in ["update","delete"]:

        sessionId = request.cookies.get("session_id")
        userId = get_session_data(sessionId).user_id

        conn = db_connect()

        try:
            with conn:
                cursor = conn.cursor()
            
                cursor.execute(
                    "select user_name from M_User "
                    "where user_id = %s and delete_flg = 0 ",
                    (userId,)
                )
                user_data = cursor.fetchone()
        finally:
            conn.close()

    return templates.TemplateResponse(
        request=request,
        name="edit_user.html",
        context={
            "mode": mode,
            "userName": user_data[0] if mode in ["update","delete"] else ""
        }
    )

@app.post("/create_user")
def create_user(request: Request,
             userName: str = Form(...),
             password: str = Form(...)):
    
    conn = db_connect()

    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select * from M_User "
                "where user_name = %s and delete_flg = 0",
                (userName,)
            )
            user_data = cursor.fetchone()
    finally:
        conn.close()

    if user_data:
        return JSONResponse(
            { "success": False,
                "message": "ユーザー名は既に使用されています"
            })

    hashed_password = get_password_hash(password)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "Insert into M_User "
                "(user_name, hashed_password, delete_flg, update_date,create_date) "
                "values "
                "(%s, %s, %s, %s, %s)",
                (userName, 
                 hashed_password,
                 0,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/",
         "usernamedisplay": userName,
            "condition_message": "登録が完了しました。ログイン画面に戻ります。"
        })

    return response

@app.post("/update_user")
def update_user(request: Request,
             userName: str = Form(...),
             password: str = Form(...)):

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select * from M_User "
                "where user_name = %s and delete_flg = 0",
                (userName,)
            )
            user_data = cursor.fetchone()
    finally:
        conn.close()

    if user_data:
        return JSONResponse(
            { "success": False,
                "message": "ユーザー名は既に使用されています"
            })

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "Update M_User "
                "set user_name = %s, hashed_password = %s, update_date = %s "
                "where user_id = %s and delete_flg = 0",
                (userName, 
                 get_password_hash(password),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 userId)
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/",
         "usernamedisplay": userName,
         "condition_message": "更新が完了しました。ログイン画面に戻ります。"
        })

    return response

@app.post("/delete_user")
def delete_user(request: Request,
             userName: str = Form(...)):
    
    conn = db_connect()

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    try:    
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "update M_User "
                "set delete_flg = 1 "
                "where user_id = %s ",
                (userId,)
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/",
         "usernamedisplay": userName,
            "condition_message": "削除が完了しました。ログイン画面に戻ります。"
        })

    return response

@app.get("/list_syntax", response_class=HTMLResponse)
def list_syntax(request: Request):

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    syntax_master_data = get_syntax_master_data(userId)

    return templates.TemplateResponse(
        request=request,
        name="list_syntax.html",
        context={
            "syntax_master_data": syntax_master_data
        }
    )

@app.get("/edit_syntax", response_class=HTMLResponse)
def edit_syntax(
        request: Request,
        mode: str = Query("create"),
        syntaxId: int | None = None
):

    syntax_data = None

    if mode in ["update","delete"]:

        sessionId = request.cookies.get("session_id")
        userId = get_session_data(sessionId).user_id

        conn = db_connect()

        try:
            with conn:
                cursor = conn.cursor()
            
                cursor.execute(
                    "select syntax_id, syntax, meaning from M_Syntax "
                    "where user_id = %s and syntax_id =%s",
                    (userId,
                    syntaxId)
                )
                syntax_data = cursor.fetchone()
        finally:
            conn.close()

    return templates.TemplateResponse(
        request=request,
        name="edit_syntax.html",
        context={
            "mode": mode,
            "syntax_id": syntax_data[0] if mode in ["update","delete"] else "",
            "syntax": syntax_data[1] if mode in ["update","delete"] else "",
            "meaning": syntax_data[2]if mode in ["update","delete"] else "",
        }
    )
    
@app.post("/create_syntax")
def create_syntax(request: Request,
             syntaxId: Optional[str] = Form(default=""),
             automaticNumbering: bool = Form(...),
             syntax: str = Form(...),
             meaning: str = Form(...)):

    conn = db_connect()

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    useSyntaxId = ''
    if not automaticNumbering:
        try:
            with conn:
                cursor = conn.cursor()
            
                cursor.execute(
                    "select * from M_Syntax "
                    "where user_id = %s and Syntax_id = %s and delete_flg = 0",
                    (userId,
                     syntaxId)
                )
                syntax_data = cursor.fetchone()

                if syntax_data:
                    return JSONResponse(
                        { "success": False,
                        "message": "シンタックスIDは既に使用されています"
                        })
        finally:
            conn.close()
        
        useSyntaxId = syntaxId
    else:
        try:
            with conn:
                cursor = conn.cursor()

                cursor.execute(
                    "select MAX(Syntax_id) from M_Syntax "
                    "where user_id = %s",
                    (userId,)
                )
                syntax_data = cursor.fetchone()
        finally:
            conn.close()
    
    conn = db_connect()

    if not syntax_data[0]:
        useSyntaxId = 1
    else:
        useSyntaxId = syntax_data[0] + 1

    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "Insert into M_Syntax "
                "(user_id, syntax_id, syntax, meaning, studied_date, study_number, true_number, false_number, true_rate, review_interval, next_review_date, delete_flg, update_date, create_date) "
                "values "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (userId, 
                useSyntaxId, 
                syntax,
                meaning,
                initial_yyyymmdd, 0, 0, 0, 0, 0, initial_yyyymmdd, 0,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/start",
         "syntaxIdDisplay": useSyntaxId,
         "syntaxDisplay": syntax,
         "meaningDisplay": meaning,
         "condition_message": "登録が完了しました。"
        })

    return response

@app.post("/update_syntax")
def update_syntax(request: Request,
             syntaxId: str = Form(...),
             syntax: str = Form(...),
             meaning: str = Form(...)):

    conn = db_connect()

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "update M_Syntax "
                "set syntax = %s, meaning  = %s, update_date = %s "
                "where user_id = %s and syntax_id = %s",
                (syntax,
                meaning,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                userId, 
                syntaxId)
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/start",
         "syntaxIdDisplay": syntaxId,
         "syntaxDisplay": syntax,
         "meaningDisplay": meaning,
         "condition_message": "更新が完了しました。"
        })
    
    return response

@app.post("/delete_syntax")
def delete_syntax(request: Request,
             syntaxId: str = Form(...),
             syntax: str = Form(...),
             meaning: str = Form(...)):

    conn = db_connect()

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "update M_Syntax "
                "set delete_flg = 1 "
                "where user_id = %s and syntax_id = %s",
                (userId, 
                syntaxId)
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/start",
         "syntaxIdDisplay": syntaxId,
         "syntaxDisplay": syntax,
         "meaningDisplay": meaning,
         "condition_message": "削除が完了しました。"
        })
    
    return response

@app.post("/login")
def login(request: Request,
          username: str = Form(...),
          password: str = Form(...)):
    
    conn = db_connect()

    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select * from M_User "
                "where user_name = %s and delete_flg = 0",
                (username,)
            )
            user_data = cursor.fetchone()
    finally:
        conn.close()

    if not user_data:
        return JSONResponse(
            { "success": False,
             "message": "ユーザー名またはパスワードが間違っています"
            })
    
    if not verify_password(password, user_data[2]):
        return JSONResponse(
            { "success": False,
             "message": "ユーザー名またはパスワードが間違っています"
            })
    
    sessionId = str(uuid.uuid4())

    conn = db_connect()

    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "Insert into T_Session "
                "(session_id, user_id, current_start_id, update_date, create_date) "
                "values "
                "(%s, %s, %s, %s, %s)",
                (sessionId,
                 user_data[0],
                 0,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/start",
         "username": username
        })
    
    response.set_cookie(
        key="session_id",
        value=sessionId,
        httponly=True
    )
    
    return response

@app.get("/logout")
def logout(request: Request):

    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(key="session_id")

    return response

@app.get("/start", response_class=HTMLResponse)
def start_page(request: Request):

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    return templates.TemplateResponse(
        request=request,
        name="start.html",
        context={
            "pending": get_pending_transaction(userId),
            "ai_providers": get_ai_provider_master_data(),
            "selected_ai_provider": get_ai_provider(request),
        }
    )

@app.post("/start")
def start(request: Request,
          numberquestions: int = Form(...),
          levelCategorySelect: str = Form(...),
          levelSelect: str = Form(...),
          aiProviderSelect: int = Form(DEFAULT_AI_PROVIDER)):

    if aiProviderSelect not in [row[0] for row in get_ai_provider_master_data()]:
        return JSONResponse({
            "success": False,
            "message": "AIを選択してください"
        })

    if numberquestions <= 0:
        return JSONResponse({
            "success": False,
            "message": "有効な数字を入力してください"
        })
    
    if numberquestions > 20:
        return JSONResponse({
            "success": False,
            "message": "一回に学習できる問題数は20問までです"
        })

    sessionId = request.cookies.get("session_id")
    
    sessionData = get_session_data(sessionId)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select MAX(start_id) "
                "from T_Start "
                "where session_id = %s",
                (sessionId,)
            )
            max_start_id = cursor.fetchone()
    finally:
        conn.close()

    if max_start_id[0] is None:
        start_id = 1
    else:
        start_id = max_start_id[0] + 1

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select 1 from M_Syntax "
                "where user_id = %s and delete_flg= 0",
                (sessionData.user_id,)
            )
            syntax_data = cursor.fetchall()

            cursor.execute(
                "select syntax_id, syntax, meaning "
                "from M_Syntax "
                "where user_id = %s and next_review_date <= %s and delete_flg = 0 "
                "order by next_review_date, true_rate, syntax_id "
                "limit %s",
                (sessionData.user_id,
                 datetime.now().strftime("%Y%m%d"),
                 numberquestions)
            )
            target_syntax_data = cursor.fetchall()

            cursor.execute(
                "select count(1) "
                "from M_Syntax "
                "where user_id = %s and next_review_date <= %s and delete_flg = 0 ",
                (sessionData.user_id,
                 datetime.now().strftime("%Y%m%d"))
            )
            count_syntax_data = cursor.fetchone()
    finally:
        conn.close()

    if not syntax_data:
        return JSONResponse({
            "success": False,
            "message": "シンタックスが登録されていません。登録してください。"
    })

    if not target_syntax_data:
        return JSONResponse({
            "success": False,
            "message": "練習対象のシンタックスがありません。"
    })

    if count_syntax_data[0] < numberquestions:
        return JSONResponse({
            "success": False,
            "message": "練習対象のシンタックス数( " + str(count_syntax_data[0]) + " )が指定した問題数分ありません。新しいシンタックスを追加する、もしくは問題数を減らしてください。"
    })

    pending = get_pending_transaction(sessionData.user_id)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            if pending:
                cursor.execute(
                    "update T_Start "
                    "set complete_flg = 1, update_date = %s "
                    "where session_id = %s and start_id = %s",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     pending["session_id"],
                     pending["start_id"])
                )

            cursor.execute("Insert into T_Start "
                           "(session_id, start_id, start_date, number_questions, level_category, level, ai_provider, complete_flg, previous_session_id, previous_start_id, update_date, create_date) "
                           "values "
                           "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                           (sessionId,
                            start_id,
                            datetime.now().strftime("%Y%m%d"),
                            numberquestions,
                            levelCategorySelect,
                            levelSelect,
                            aiProviderSelect,
                            0,
                            None,
                            None,
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

            cursor.execute("update T_Session set current_start_id = %s, update_date = %s where session_id = %s",
                           (start_id,
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            sessionId))
    finally:
        conn.close()

    rowNumber = 0

    if levelCategorySelect == "1":
        levelCategoryname = "CEFR"

        if levelSelect == "1":
            levelname = "A1"
        elif levelSelect == "2":
            levelname = "A2"
        elif levelSelect == "3":
            levelname = "B1"
        elif levelSelect == "4":
            levelname = "B2"
        elif levelSelect == "5":
            levelname = "C1"
        else:
            levelname = "C2"

    elif levelCategorySelect == "2":
        levelCategoryname = "IELTS"
        
        if levelSelect == "1":
            levelname = "5.0"
        elif levelSelect == "2":
            levelname = "6.0"
        elif levelSelect == "3":
            levelname = "7.0"
        elif levelSelect == "4":
            levelname = "8.0"
        else:
            levelname = "9.0"
    else:
        levelCategoryname = "TOEIC"

        if levelSelect == "1":
            levelname = "500"
        elif levelSelect == "2":
            levelname = "600"
        elif levelSelect == "3":
            levelname = "700"
        elif levelSelect == "4":
            levelname = "800"
        else:
            levelname = "900"

    pending_syntax = {str(syntax[0]): (syntax[1], syntax[2]) for syntax in target_syntax_data}
    japanese_sentences = {}
    remaining_ids = list(pending_syntax.keys())

    MAX_GENERATION_ATTEMPTS = 5

    for attempt in range(MAX_GENERATION_ATTEMPTS):
        if not remaining_ids:
            break

        # call the selected AI API to generate questions for the remaining syntax IDs
        gen_response = call_ai_api(
            aiProviderSelect,
            prompt=build_generation_prompt(
                [(syntax_id, *pending_syntax[syntax_id]) for syntax_id in remaining_ids],
                levelCategoryname,
                levelname,
            ),
            response_schema=QuestionList,
        )
        generated = QuestionList.model_validate_json(gen_response).questions

        print(f"1-prompt: {build_generation_prompt([(syntax_id, *pending_syntax[syntax_id]) for syntax_id in remaining_ids], levelCategoryname, levelname)}")
        print(f"generated: {generated}")

        for q in generated:
            if q.syntax_id in pending_syntax:
                japanese_sentences[q.syntax_id] = q.japanese_sentence

        # missing_ids are those for which we did not get a valid japanese_sentence from Gemini
        missing_ids = [syntax_id for syntax_id in remaining_ids if syntax_id not in japanese_sentences]

        # to_validate_ids are those for which we got a japanese_sentence and need to validate them
        to_validate_ids = [syntax_id for syntax_id in remaining_ids if syntax_id in japanese_sentences]

        invalid_ids = []

        if to_validate_ids:
            # call the selected AI API to validate the generated questions
            val_response = call_ai_api(
                aiProviderSelect,
                prompt=build_validation_prompt(
                    [(syntax_id, *pending_syntax[syntax_id], japanese_sentences[syntax_id]) for syntax_id in to_validate_ids],
                    levelCategoryname,
                    levelname,
                ),
                response_schema=ValidationList,
            )
            validations = ValidationList.model_validate_json(val_response).validations

            print(f"2-prompt: {build_validation_prompt([(syntax_id, *pending_syntax[syntax_id], japanese_sentences[syntax_id]) for syntax_id in to_validate_ids], levelCategoryname, levelname)}")
            print(f"validations: {validations}")

            # invalid_ids are those for which the validation failed
            invalid_ids = [v.syntax_id for v in validations if not v.is_correct]

        remaining_ids = missing_ids + invalid_ids

        print(f"Attempt {attempt + 1}: Remaining invalid/missing syntax ID count: {len(remaining_ids)}")

        if len(remaining_ids) > 0:
            print(f"Remaining missing syntax IDs: {missing_ids}")
            print(f"Remaining invalid syntax IDs: {invalid_ids}")
            print(f"Japanese sentences generated so far: {japanese_sentences}")

    if remaining_ids:
        # Gemini kept flagging (or failing to return) these after all attempts; proceed with
        # whatever was last generated for them rather than blocking the user's session.
        print(f"japanese_sentence still invalid/missing after {MAX_GENERATION_ATTEMPTS} attempts: {remaining_ids}")

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            for syntax in target_syntax_data:

                rowNumber += 1

                cursor.execute(
                    "Insert into T_History "
                    "(session_id, start_id, row_num, syntax_id, japanese_sentence, update_date, create_date) "
                    "values "
                    "(%s, %s, %s, %s, %s, %s, %s)",
                    (sessionId,
                     start_id,
                     rowNumber,
                     syntax[0],
                     japanese_sentences.get(str(syntax[0]), ""),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                )
    finally:
        conn.close()

    response = JSONResponse(
        { "success": True,
         "next": "/question"
        })

    # remember the chosen AI so the start page pre-selects it next time
    response.set_cookie(key="ai_provider", value=str(aiProviderSelect), httponly=True)

    return response

@app.post("/resume_transaction")
def resume_transaction(request: Request,
                        sessionId: str = Form(...),
                        startId: int = Form(...)):

    currentSessionId = request.cookies.get("session_id")

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "select start_date, number_questions, level_category, level, ai_provider "
                "from T_Start "
                "where session_id = %s and start_id = %s",
                (sessionId, startId)
            )
            old_start = cursor.fetchone()

            cursor.execute(
                "select row_num, syntax_id, japanese_sentence, answer, result, correct_answer, explanation, manual_fix_flg "
                "from T_History "
                "where session_id = %s and start_id = %s "
                "order by row_num",
                (sessionId, startId)
            )
            old_history = cursor.fetchall()

            cursor.execute(
                "select MAX(start_id) "
                "from T_Start "
                "where session_id = %s",
                (currentSessionId,)
            )
            max_start_id = cursor.fetchone()

            newStartId = 1 if max_start_id[0] is None else max_start_id[0] + 1

            cursor.execute(
                "Insert into T_Start "
                "(session_id, start_id, start_date, number_questions, level_category, level, ai_provider, complete_flg, previous_session_id, previous_start_id, update_date, create_date) "
                "values "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (currentSessionId,
                 newStartId,
                 old_start[0],
                 old_start[1],
                 old_start[2],
                 old_start[3],
                 old_start[4],
                 0,
                 sessionId,
                 startId,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )

            for row in old_history:
                cursor.execute(
                    "Insert into T_History "
                    "(session_id, start_id, row_num, syntax_id, japanese_sentence, answer, result, correct_answer, explanation, manual_fix_flg, update_date, create_date) "
                    "values "
                    "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (currentSessionId,
                     newStartId,
                     row[0],
                     row[1],
                     row[2],
                     row[3],
                     row[4],
                     row[5],
                     row[6],
                     row[7],
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                )

            cursor.execute(
                "update T_Start "
                "set complete_flg = 1, update_date = %s "
                "where session_id = %s and start_id = %s",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 sessionId,
                 startId)
            )

            cursor.execute(
                "update T_Session "
                "set current_start_id = %s, update_date = %s "
                "where session_id = %s",
                (newStartId,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 currentSessionId)
            )
    finally:
        conn.close()

    return JSONResponse({
        "success": True,
        "next": "/question"
    })

@app.get("/question")
def question_page(request: Request):

    sessionId = request.cookies.get("session_id")
    current_start_id = get_session_data(sessionId).current_start_id
    userId = get_session_data(sessionId).user_id
    startData = get_start_data(sessionId, current_start_id)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
            
            cursor.execute(
                "select syntax_id, japanese_sentence, row_num "
                "from T_History "
                "where session_id = %s and start_id = %s and answer is null "
                "order by row_num limit 1",
                (sessionId,
                current_start_id)
            )
            question_data = cursor.fetchone()

            cursor.execute(
                "select syntax "
                "from M_Syntax "
                "where User_id = %s and Syntax_id = %s ",
                (userId,
                 question_data[0])
            )
            syntax_data = cursor.fetchone()

    finally:
        conn.close()

    return templates.TemplateResponse(
        request,
        "question.html",
        {
            "sessionId": sessionId,
            "startId": current_start_id,
            "rowNumber": question_data[2],
            "numberquestions": startData.number_questions,
            "levelCategory": startData.level_category,
            "level": startData.level,
            "japaneseSentence": question_data[1],
            "syntax": syntax_data[0]
        }
    )

@app.post("/answer")
def answer(request: Request,
           sessionId: str = Form(...),
           startId: str = Form(...),
           rowNumber: int = Form(...),
           answer: str = Form(...)):

    sessionData = get_session_data(sessionId)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select M1.syntax, T1.japanese_sentence, T2.number_questions, T2.ai_provider "
                "from T_History T1 "
                "inner join M_Syntax M1 "
                "on M1.user_id = %s and M1.syntax_id = T1.syntax_id "
                "inner join T_Start T2 "
                "on T2.session_id = T1.session_id and T2.start_id = T1.start_id "
                "where T1.session_id = %s and T1.start_id = %s and T1.row_num = %s",
                (sessionData.user_id,
                 sessionId,
                 startId,
                 rowNumber)
            )
            syntax_data = cursor.fetchone()
    finally:
        conn.close()

    response_api = call_ai_api(
        syntax_data[3],
        prompt=build_evaluate_prompt(answer, syntax_data[0], syntax_data[1]),
        response_schema=EvaluationList,
    )
    evaluations = EvaluationList.model_validate_json(response_api).evaluations

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "update T_History "
                "set answer = %s, result = %s, correct_answer = %s, explanation = %s, update_date = %s "
                "where session_id = %s and start_id = %s and row_num = %s",
                (answer,
                 evaluations[0].result,
                 evaluations[0].correct_answer,
                 evaluations[0].explanation,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 sessionId,
                 startId,
                 rowNumber) 
            )

            cursor.execute(
                "update M_Syntax M1 "
                "set studied_date = %s, "
                "study_number = study_number + 1, "
                "true_number = CASE WHEN T1.result = 1 THEN true_number + 1 ELSE true_number END, "
                "false_number = CASE WHEN T1.result = 0 THEN false_number + 1 ELSE false_number END, "
                "review_interval = CASE "
                "                      WHEN T1.result = 0 THEN 0 "
                "                      ELSE "
                "                          CASE "
                "                              WHEN review_interval = 0 THEN 1 "
                "                              WHEN review_interval = 16 THEN review_interval "
                "                              ELSE review_interval * 2 "
                "                          END "
                "                  END, "
                "update_date = %s "
                "from T_History T1 "
                "where T1.session_id = %s and T1.start_id = %s and T1.row_num = %s "
                "and M1.user_id = %s and T1.syntax_id = M1.syntax_id",
                (datetime.now().strftime("%Y%m%d"),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 sessionId,
                 startId,
                 rowNumber,
                 sessionData.user_id)
            )

            cursor.execute(
                "update M_Syntax M1 "
                "set true_rate = ROUND((CAST(true_number AS NUMERIC) / CAST(study_number AS NUMERIC)) * 100, 1), "
                "next_review_date = CASE "
                "                       WHEN T1.result = 1 THEN  "
                "                           to_char( "
                "                               to_date(studied_date, 'YYYYMMDD') + (review_interval || ' days')::interval, "
                "                               'YYYYMMDD' "
                "                           ) "
                "                       ELSE "
                "                           studied_date "
                "                   END, "
                "update_date = %s "
                "from T_History T1 "
                "where T1.session_id = %s and T1.start_id = %s and T1.row_num = %s "
                "and M1.user_id = %s and T1.syntax_id = M1.syntax_id",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 sessionId,
                 startId,
                 rowNumber,
                 sessionData.user_id)
            )

    finally:
        conn.close()

    finished = False
    if syntax_data[2] == rowNumber:
        finished = True

    if finished:
        conn = db_connect()
        try:
            with conn:
                cursor = conn.cursor()

                cursor.execute(
                    "update T_Start "
                    "set complete_flg = 1, update_date = %s "
                    "where session_id = %s and start_id = %s",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     sessionId,
                     startId)
                )
        finally:
            conn.close()

    return JSONResponse({
        "success": True,
        "result": "correct" if evaluations[0].result == 1 else "incorrect",
        "correct_answer": evaluations[0].correct_answer,
        "explanation": evaluations[0].explanation,
        "finished": finished
    })

@app.post("/fix_result")
def fix_result(request: Request,
                startId: str = Form(...),
                rowNumber: int = Form(...)):

    sessionId = request.cookies.get("session_id")
    userId = get_session_data(sessionId).user_id

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "update T_History "
                "set result = 1, manual_fix_flg = 1, update_date = %s "
                "where session_id = %s and start_id = %s and row_num = %s and result = 0 "
                "returning syntax_id",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 sessionId,
                 startId,
                 rowNumber)
            )
            fixed_row = cursor.fetchone()

            if fixed_row:
                syntaxId = fixed_row[0]

                cursor.execute(
                    "update M_Syntax "
                    "set true_number = true_number + 1, "
                    "false_number = false_number - 1, "
                    "true_rate = ROUND((CAST(true_number + 1 AS NUMERIC) / CAST(study_number AS NUMERIC)) * 100, 1), "
                    "update_date = %s "
                    "where user_id = %s and syntax_id = %s",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     userId,
                     syntaxId)
                )

                cursor.execute(
                    "update M_Syntax "
                    "set review_interval = CASE "
                    "                          WHEN review_interval = 0 THEN 1 "
                    "                          WHEN review_interval = 16 THEN review_interval "
                    "                          ELSE review_interval * 2 "
                    "                       END, "
                    "update_date = %s "
                    "where user_id = %s and syntax_id = %s",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     userId,
                     syntaxId)
                )

                cursor.execute(
                    "update M_Syntax "
                    "set next_review_date = to_char( "
                    "                            to_date(studied_date, 'YYYYMMDD') + (review_interval || ' days')::interval, "
                    "                            'YYYYMMDD' "
                    "                        ), "
                    "update_date = %s "
                    "where user_id = %s and syntax_id = %s",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     userId,
                     syntaxId)
                )
    finally:
        conn.close()

    return JSONResponse({"success": True})

MAX_TRANSCRIBE_BYTES = 5 * 1024 * 1024  # ~80 seconds of 16kHz mono WAV

@app.post("/transcribe")
def transcribe(sessionId: str = Form(...),
               audio: UploadFile = File(...)):
    """Voice-input fallback: transcribe recorded English speech with Gemini."""

    if not session_exists(sessionId):
        return JSONResponse({"error": "invalid session"}, status_code=401)

    audio_bytes = audio.file.read(MAX_TRANSCRIBE_BYTES + 1)
    if not audio_bytes:
        return JSONResponse({"error": "empty audio"}, status_code=400)
    if len(audio_bytes) > MAX_TRANSCRIBE_BYTES:
        return JSONResponse({"error": "audio too long"}, status_code=413)

    gemini_models = [row[2] for row in get_ai_provider_master_data()
                     if row[0] // AI_PROVIDER_ID_BLOCK == AI_PROVIDER_GEMINI]
    if not gemini_models:
        return JSONResponse({"error": "no Gemini model in M_AI_Provider"}, status_code=500)

    try:
        with genai.Client(api_key=os.getenv("GEMINI_API_KEY")) as client:
            response_api = call_gemini_with_retry(
                client,
                model=gemini_models[0],
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type=audio.content_type or "audio/wav"),
                    "Transcribe this English speech exactly as spoken. "
                    "Do not correct grammar or wording. "
                    "Return only the transcript text, with no quotes or extra words. "
                    "If there is no speech, return an empty string.",
                ],
            )
    except Exception as e:
        print(f"transcribe error: {e}")
        return JSONResponse({"error": "transcription failed"}, status_code=502)

    return JSONResponse({"text": (response_api.text or "").strip()})

def session_exists(sessionId: str) -> bool:
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "select 1 from T_Session where session_id = %s",
                (sessionId,)
            )
            return cursor.fetchone() is not None
    finally:
        conn.close()

@app.get("/result")
def result_page(request: Request):

    sessionId = request.cookies.get("session_id")
    sessionData = get_session_data(sessionId)

    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select "
                "sum(case when result = 1 then 1 else 0 end) as correct_count, "
                "sum(case when result = 0 then 1 else 0 end) as incorrect_count "
                "from T_History "
                "where session_id = %s and start_id = %s",
                (sessionId,
                 sessionData.current_start_id)
            )
            result_data = cursor.fetchone()
    finally:
        conn.close()

    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "sessionId": sessionId,
            "startId": sessionData.current_start_id,
            "true_count": result_data[0],
            "false_count": result_data[1],
            "true_rate": round((result_data[0] / (result_data[0] + result_data[1])) * 100, 1) if (result_data[0] + result_data[1]) > 0 else 0,
            "false_syntax_id_list": get_false_syntax_id_list(sessionId, sessionData),
            "wrong_answers": get_wrong_answers(sessionId, sessionData),
        }
    )

def db_connect():
    load_dotenv()
    DATABASE_URL = os.getenv("DATABASE_URL")
    conn = psycopg2.connect(DATABASE_URL)
    return conn

def get_password_hash(password: str) -> str:
    password_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password_bytes, salt)
    return hashed.decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def build_generation_prompt(items, levelCategoryname: str, levelname: str) -> str:

    items_text = "\n".join(
        f"- syntax_id: {syntax_id}, syntax: {syntax}, meaning: {meaning}"
        for syntax_id, syntax, meaning in items
    )

    return (
        "For each of the following English syntax items, please generate a target sentence written ENTIRELY IN JAPANESE.\n"
        "The user will translate this Japanese sentence into English to test their understanding of the syntax. "
        f"The vocabulary and grammar should be appropriate for {levelCategoryname} {levelname}.\n"
        "CRITICAL REQUIREMENT: The `japanese_sentence` MUST be written 100% in Japanese. Do not include any English words or phrases in it.\n\n"
        f"{items_text}\n\n"
        "The response must be in JSON format with the following structure:\n"
        '{"questions": [{"syntax_id": "<syntax_id>", "syntax": "<syntax>", "japanese_sentence": "<sentence in Japanese ONLY>"}, ...]}\n'
        "Ensure exactly one entry for each syntax_id listed above."    )

def build_validation_prompt(items, levelCategoryname: str, levelname: str) -> str:

    items_text = "\n".join(
        f"- syntax_id: {syntax_id}, syntax: {syntax}, meaning: {meaning}, japanese_sentence: {japanese_sentence}"
        for syntax_id, syntax, meaning, japanese_sentence in items
    )

    return (
        f"For each item below, strictly check two things:\n"
        f"1. Whether `japanese_sentence` is **written entirely in Japanese** (if it contains English or any other non-Japanese language, it must be marked as false immediately).\n"
        f"2. Whether it correctly and naturally uses the given English syntax and matches its meaning, at a level appropriate for {levelCategoryname} {levelname}.\n\n"
        f"{items_text}\n\n"
        "The response must be in JSON format with the following structure: "
        '{"validations": [{"syntax_id": "<syntax_id>", "is_correct": <is_correct>, "reason": "<reason>"}, ...]}, '
        "with exactly one entry for each syntax_id listed above."    )

def build_evaluate_prompt(user_answer: str, syntax: str, japanese_sentence: str) -> str:
    return (
        "Please evaluate the following English sentence if it is use following syntax correctly and if it is correct compared to following japanese sentence. english sentence:"
        f"{user_answer}, syntax: {syntax}, japanese sentence: {japanese_sentence}. "
        "The response should be in JSON format with the following structure: "
        '{"evaluations": [{"result": "<result>", "correct_answer": "<correct_answer>", "Explanation": "<Explanation>"}, ...]}, '
        '"<result> can be either 1(means \'correct\') or 0(means \'incorrect\'). '
        "If the answer is incorrect, provide the correct answer in <correct_answer> "
        "and a brief within 100 characters explanation in <Explanation>."
    )

def get_ai_provider(request: Request) -> int:
    """ai_provider_id last chosen on the start page (stored in a cookie), used to pre-select the dropdown."""
    provider = request.cookies.get("ai_provider", "")
    return int(provider) if provider.isdigit() else DEFAULT_AI_PROVIDER

def get_ai_provider_master_data():
    """Active rows of M_AI_Provider as [(ai_provider_id, ai_provider_name, model_name), ...]."""
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "select ai_provider_id, ai_provider_name, model_name "
                "from M_AI_Provider "
                "where delete_flg = 0 "
                "order by ai_provider_id"
            )
            ai_provider_data = cursor.fetchall()
    finally:
        conn.close()

    return ai_provider_data

def get_ai_model_name(ai_provider_id: int) -> str:
    """model_name of the given ai_provider_id in M_AI_Provider."""
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "select model_name "
                "from M_AI_Provider "
                "where ai_provider_id = %s",
                (ai_provider_id,)
            )
            model_data = cursor.fetchone()
    finally:
        conn.close()

    if model_data is None:
        raise ValueError(f"ai_provider_id {ai_provider_id} is not registered in M_AI_Provider")

    return model_data[0]

def call_ai_api(ai_provider_id: int, prompt: str, response_schema: type[BaseModel]) -> str:
    """Send the prompt to the AI model of the given ai_provider_id and return the JSON text."""
    model = get_ai_model_name(ai_provider_id)
    provider = ai_provider_id // AI_PROVIDER_ID_BLOCK

    if provider == AI_PROVIDER_GEMINI:
        return call_gemini_api(prompt=prompt, response_schema=response_schema, model=model).text
    if provider == AI_PROVIDER_CEREBRAS:
        return call_cerebras_api(prompt=prompt, response_schema=response_schema, model=model)

    raise ValueError(f"ai_provider_id {ai_provider_id} has no API implementation")

def call_gemini_api(prompt: str, response_schema: BaseModel, model: str):

    api_key = os.getenv("GEMINI_API_KEY")

    with genai.Client(api_key=api_key) as client:
        response_api = call_gemini_with_retry(
            client,
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=response_schema,
            ),
        )
    
    return response_api

def call_gemini_with_retry(client, **kwargs):

    MAX_RETRIES = 3
    last_error = None

    for attempt in range(MAX_RETRIES):

        try:
            return client.models.generate_content(**kwargs)
            
        except Exception as e:
            last_error = e

            if "503" not in str(e):
                raise

            if attempt < MAX_RETRIES - 1:
                wait = 2 ** attempt
                time.sleep(wait)

    raise last_error

def call_cerebras_api(prompt: str, response_schema: type[BaseModel], model: str) -> str:
    """Send the prompt to Cerebras and return the JSON text that matches response_schema."""

    api_key = os.getenv("CEREBRAS_API_KEY")

    # max_retries: the SDK retries 429 / 5xx / connection errors with exponential backoff
    with Cerebras(api_key=api_key, max_retries=3) as client:
        completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=model,
            max_completion_tokens=8192,
            temperature=0.2,
            top_p=1,
            stream=False,
            reasoning_effort="medium",
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": response_schema.__name__,
                    "strict": True,
                    "schema": build_strict_json_schema(response_schema),
                },
            },
        )

    return completion.choices[0].message.content

def build_strict_json_schema(response_schema: type[BaseModel]) -> dict:
    """Pydantic JSON schema with additionalProperties=false on every object (required by strict mode)."""

    def strict(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                node["additionalProperties"] = False
            node.pop("title", None)
            for value in node.values():
                strict(value)
        elif isinstance(node, list):
            for value in node:
                strict(value)
        return node

    return strict(response_schema.model_json_schema())

def get_false_syntax_id_list(sessionId: str, sessionData: sessionData):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select M1.syntax_id, M1.syntax, T1.japanese_sentence, T1.answer "
                "from T_History T1 "
                "inner join M_Syntax M1 "
                "on M1.user_id = %s and T1.syntax_id = M1.syntax_id "
                "where T1.session_id = %s and T1.start_id = %s and T1.result = 0 "
                "order by T1.row_num",
                (sessionData.user_id,
                 sessionId,
                 sessionData.current_start_id)
            )
            false_syntax_data = cursor.fetchall()
    finally:
        conn.close()
    
    false_syntax_id_list = []
    for row in false_syntax_data:
        false_syntax_id_list.append(row[0])

    return false_syntax_id_list

def get_syntax_master_data(userId: str):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select ROW_NUMBER() OVER (ORDER BY Syntax_id) AS row_num, "
                "syntax_id, syntax, meaning, studied_date, study_number, true_number, false_number, true_rate, review_interval, next_review_date "
                "from M_Syntax "
                "where user_id = %s and delete_flg = 0 "
                "order by Syntax_id",
                (userId,)
            )
            syntax_data = cursor.fetchall()
    finally:
        conn.close()
    
    syntax_master_data = []
    for row in syntax_data:
        syntax_master_data.append({
            "no": row[0],
            "syntax_id": row[1],
            "syntax": row[2],
            "meaning": row[3],
            "studied_date": row[4],
            "study_number": row[5],
            "true_number": row[6],
            "false_number": row[7],
            "true_rate": row[8],
            "review_interval": row[9],
            "next_review_date": row[10],
        })

    return syntax_master_data

def get_wrong_answers(sessionId: str, sessionData: sessionData):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select M1.syntax_id, M1.syntax, T1.row_num, T1.japanese_sentence, T1.answer, T1.correct_answer, T1.explanation "
                "from T_History T1 "
                "inner join M_Syntax M1 "
                "on M1.user_id = %s and T1.syntax_id = M1.syntax_id "
                "where T1.session_id = %s and T1.start_id = %s and T1.result = 0 "
                "order by T1.row_num",
                (sessionData.user_id,
                 sessionId,
                 sessionData.current_start_id)
            )
            wrong_answers_data = cursor.fetchall()
    finally:
        conn.close()
    
    wrong_answers = []
    for row in wrong_answers_data:
        wrong_answers.append({
            "syntax_id": row[0],
            "syntax": row[1],
            "row_num": row[2],
            "japanese_sentence": row[3],
            "answer": row[4],
            "correct_answer": row[5],
            "explanation": row[6],
        })

    return wrong_answers

def get_pending_transaction(userId: int):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                "select s.session_id, s.current_start_id, ts.start_date, ts.number_questions, "
                "sum(case when th.answer is not null then 1 else 0 end) as completed_count "
                "from T_Session s "
                "inner join T_Start ts on ts.session_id = s.session_id and ts.start_id = s.current_start_id "
                "inner join T_History th on th.session_id = ts.session_id and th.start_id = ts.start_id "
                "where s.user_id = %s and ts.complete_flg = 0 and s.current_start_id <> 0 "
                "group by s.session_id, s.current_start_id, ts.start_date, ts.number_questions "
                "limit 1",
                (userId,)
            )
            pending_data = cursor.fetchone()
    finally:
        conn.close()

    if not pending_data:
        return None

    return {
        "session_id": pending_data[0],
        "start_id": pending_data[1],
        "start_date": pending_data[2],
        "completed_count": pending_data[4],
        "total_count": pending_data[3]
    }

def get_session_data(sessionId: str):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select * "
                "from T_Session "
                "where session_id = %s",
                (sessionId,)
            )
            session_data = cursor.fetchone()
    finally:
        conn.close()

    return sessionData(
        session_id = session_data[0],
        user_id = session_data[1],
        current_start_id = session_data[2]
    )

def get_start_data(sessionId: str, startId: str):
    conn = db_connect()
    try:
        with conn:
            cursor = conn.cursor()
        
            cursor.execute(
                "select session_id, start_id, start_date, number_questions, level_category, level, ai_provider "
                "from T_Start "
                "where session_id = %s and start_id = %s",
                (sessionId, startId)
            )
            start_data = cursor.fetchone()
    finally:
        conn.close()

    return startData(
        session_id = start_data[0],
        start_id = start_data[1],
        start_date = start_data[2],
        number_questions = start_data[3],
        level_category = start_data[4],
        level = start_data[5],
        ai_provider = start_data[6]
    )