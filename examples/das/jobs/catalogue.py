"""PyNote Linux 화면 확인용 예시입니다. 색인 시에는 실행하지 않습니다."""
import requests
from selenium.webdriver.common.by import By


def fetch_products(url):
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    return response.json()


def show_products(bot):
    bot.click_element(By.CSS_SELECTOR, "#show")
    bot.validate_element(By.CSS_SELECTOR, "#title", "조회 완료")
