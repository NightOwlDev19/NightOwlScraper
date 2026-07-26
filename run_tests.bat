@echo off
title NightOwl — Scraper Engine Tests
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
python test_scraper_engine.py
pause
