from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
import json
from pathlib import Path

from app.services.guardian import fetch_articles, fetch_body
from app.services.gemini import simplify_headline, simplify_body
from app.schemas import ArticlePreview, GeminiHeadlines, GeminiBody, NewsTopic, EnglishLevel
from app.database.session import create_db_and_tables, SessionDep
from app.database.crud import topic_level_checked_today, db_full, create_headlines, update_body, homepage_articles, id_level_check, articles_for_topic_level, create_topic_level_check, articles_for_level, articles_for_topic
from app.database.models import SimplifiedArticles

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield

app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["topics"] = NewsTopic
templates.env.globals["levels"] = EnglishLevel


# @app.get("/")
# def home():
#     return {"message": "Guardian AI News API is running"}

# @app.get("/")
# def home(request: Request):
#     return templates.TemplateResponse(
#     "home.html",
#         {
#         request=request,
#         "topics"=NewsTopic,
#         "levels"=EnglishLevel,
#         }
#     )

@app.get("/")
def home(request: Request, session: SessionDep):
    articles = homepage_articles(session)
    return templates.TemplateResponse(
       name= "home.html",
       request=request,
       context={
           "articles": articles
       }
    )
    
@app.get("/topic/{topic}", response_class=HTMLResponse)
def articles_by_topic(
    request: Request,
    topic: NewsTopic,
    session: SessionDep,
):
    articles = articles_for_topic(session, topic.value)

    return templates.TemplateResponse(
        name="index.html",
        request=request,
        context={
            "articles": articles,
            "topic": topic,
            "level": "Mixed",
        },
    )
    
    
@app.get("/level/{level}", response_class=HTMLResponse)
def articles_by_level(
    request: Request,
    level: EnglishLevel,
    session: SessionDep,
):
    articles = articles_for_level(session, level.value)

    return templates.TemplateResponse(
        name="index.html",
        request=request,
        context={
            "articles": articles,
            "topic": "Mixed topics",
            "level": level,
        },
    )


@app.get("/choose")
def choose_articles(
    topic: NewsTopic = Query(...),
    level: EnglishLevel = Query(...),
):
    return RedirectResponse(
        url=f"/news/{topic.value}/{level.value}",
        status_code=303,
    )


# @app.get("/articles/{topic}/{level}", response_model=list[SimplifiedArticles])
# async def get_articles(topic: NewsTopic, level: EnglishLevel, session: SessionDep):
#     existing_articles = article_check(session, topic.value, level.value)
#     if existing_articles:
#         return existing_articles
#     articles = await fetch_articles(topic.value)
#     simplified_headlines = await simplify_headline(articles, level.value)
#     saved_articles = create_headlines(
#         session=session,
#         original_articles=articles,
#         simplified_articles=simplified_headlines,
#         topic=topic.value,
#         level=level.value,  
#         )
#     return saved_articles

@app.get("/news/{topic}/{level}", response_class=HTMLResponse)
async def get_articles(
    request: Request,
    topic: NewsTopic,
    level: EnglishLevel,
    session: SessionDep,
    ):
    
    existing_check = topic_level_checked_today(session, topic.value, level.value)
    
    if existing_check:
        articles = articles_for_topic_level(
            session,
            topic.value,
            level.value,
        )
    else:
        guardian_articles = await fetch_articles(topic.value)
        saved_articles, new_articles = id_level_check(
            session,
            guardian_articles,
            level.value
            )
        if new_articles:
            simplified_headlines = await simplify_headline(
                new_articles,
                level.value,
            )
            
            newly_saved_articles = create_headlines(
                session=session,
                original_articles=new_articles,
                simplified_articles=simplified_headlines,
                topic=topic.value,
                level=level.value,  
                )
        else:
            newly_saved_articles = []
            
        create_topic_level_check(
            session,
            topic.value,
            level.value,
        )
        
        articles = saved_articles + newly_saved_articles
        
    return templates.TemplateResponse(
        name="index.html",
        request=request,
        context={
            "articles": articles,
            "topic": topic.value,
            "level": level,
        },
    )


@app.get("/news/article/{article_id}/{level}", response_class=HTMLResponse)
async def get_body(
    request: Request,
    article_id: int,
    level: EnglishLevel,
    session: SessionDep
    ):
    
    db_article = db_full(session, article_id)
    if db_article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if db_article.body:
        article=db_article
    else:
        full_article = await fetch_body(db_article.guardian_id)
        simplified_body = await simplify_body(full_article, level.value)
        article = update_body(session, db_article, simplified_body)
        
    questions = []
    vocabulary = []

    if article.questions:
        try:
            questions = json.loads(article.questions)
        except json.JSONDecodeError:
            questions = []
            
    if article.vocabulary:
        try:
            vocabulary = json.loads(article.vocabulary)
        except json.JSONDecodeError:
            vocabulary = []
            
    return templates.TemplateResponse(
        name="article.html",
        request=request,
        context={
            "article": article,
            "questions": questions,
            "vocabulary": vocabulary,
            "word_count": article.word_count,
        }
    )

@app.get("/about", response_class=HTMLResponse)
def about(request: Request):
    return templates.TemplateResponse(
        name="about.html",
        request=request
    )
    
@app.get("/games", response_class=HTMLResponse)
def games(request: Request):
    return templates.TemplateResponse(
        name="games.html",
        request=request
    )
    

GAMES_DIR = Path(__file__).resolve().parent / "games"

app.mount(
    "/games",
    StaticFiles(directory=GAMES_DIR, html=True),
    name="game_files"
)

@app.get("/robots.txt", include_in_schema=False)
def robots_txt():
    return FileResponse(
        "app/static/robots.txt",
        media_type="text/plain"
    )


# @app.get("/article/{article_id}/{level}", response_model=SimplifiedArticles)
# async def get_body(article_id: int, level: EnglishLevel, session: SessionDep):
#     db_article = db_full(session, article_id)
#     if db_article is None:
#         raise HTTPException(status_code=404, detail="Article not found")
#     if db_article.body:
#         return db_article
#     full_article = await fetch_body(db_article.guardian_id)
#     simplified_body = await simplify_body(full_article, level.value)
#     updated_article = update_body(session, db_article, simplified_body)
#     return updated_article
    
    
    

    