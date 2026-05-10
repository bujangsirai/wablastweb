import argparse
import csv
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional
from urllib.parse import quote_plus

import tkinter as tk
from tkinter import filedialog, messagebox

from selenium import webdriver
from selenium.common.exceptions import InvalidSessionIdException, TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

PROFILE_DIR = os.path.join(os.path.dirname(__file__), "chrome_profile")
DEFAULT_WAIT = 20
DEFAULT_DELAY = 0.6


@dataclass
class MessageJob:
    row_number: int
    phone: str
    message: str


def get_chrome_binary() -> Optional[str]:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Users\%USERNAME%\AppData\Local\Google\Chrome\Application\chrome.exe",
    ]
    for candidate in candidates:
        path = os.path.expandvars(candidate)
        if os.path.isfile(path):
            return path
    return None


def setup_driver() -> webdriver.Chrome:
    os.makedirs(PROFILE_DIR, exist_ok=True)

    options = Options()
    options.add_argument("--start-maximized")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-extensions")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    options.add_argument("--disable-background-networking")
    options.add_argument(f"--user-data-dir={PROFILE_DIR}")

    chrome_binary = get_chrome_binary()
    if chrome_binary:
        options.binary_location = chrome_binary

    try:
        return webdriver.Chrome(service=ChromeService(), options=options)
    except Exception as exc:
        raise RuntimeError(
            "Failed to start Chrome automation. Close all Chrome windows, update Google Chrome, "
            "then try again. If still failing, delete 'chrome_profile'.\n"
            f"Technical detail: {exc}"
        ) from exc


def is_driver_alive(driver: webdriver.Chrome) -> bool:
    try:
        _ = driver.current_url
        return True
    except Exception:
        return False


def create_logged_in_driver(wait_time: int, status_callback: Optional[Callable[[str], None]] = None) -> webdriver.Chrome:
    driver = setup_driver()
    try:
        if status_callback:
            status_callback("Opening WhatsApp Web...")
        wait_for_login(driver, timeout=max(wait_time, 120), status_callback=status_callback)
        return driver
    except Exception:
        driver.quit()
        raise


def first_clickable(wait: WebDriverWait, selectors: List[str]):
    for selector in selectors:
        try:
            return wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, selector)))
        except TimeoutException:
            continue
    raise TimeoutException(f"No clickable element found for selectors: {selectors}")


def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not digits:
        raise ValueError("Phone number must contain digits.")
    return digits


def wait_for_login(driver: webdriver.Chrome, timeout: int, status_callback: Optional[Callable[[str], None]] = None):
    driver.get("https://web.whatsapp.com/")
    start_time = time.time()
    end_time = time.time() + timeout
    prompted = False

    while time.time() < end_time:
        # WhatsApp Web UI changes often; use broad "logged-in/ready" markers.
        logged_in_markers = [
            "#pane-side",
            "div#pane-side",
            "div[data-testid='chat-list']",
            "div[data-testid='chat-list-search']",
            "div[data-testid='chat-list-search-container']",
            "div[title='Search input textbox']",
            "div[aria-label='Chat list']",
            "footer div[contenteditable='true']",
            "div[aria-label='Type a message']",
        ]
        if any(driver.find_elements(By.CSS_SELECTOR, sel) for sel in logged_in_markers):
            return

        qr_markers = [
            "canvas[aria-label*='Scan']",
            "div[data-testid='qrcode']",
        ]
        if not prompted and any(driver.find_elements(By.CSS_SELECTOR, sel) for sel in qr_markers):
            prompted = True
            if status_callback:
                status_callback("Scan QR code in WhatsApp Web, then wait for chat list...")

        # If no QR and no explicit marker after a short period, continue and let
        # per-message flow validate the session. This avoids false "stuck" cases.
        if not prompted and (time.time() - start_time) > 20:
            if status_callback:
                status_callback("Login state unclear, continuing with send flow...")
            return

        time.sleep(1)

    raise TimeoutException(
        "Login timeout. WhatsApp Web did not reach ready state in time. "
        "If you are already logged in, try deleting 'chrome_profile' and run again."
    )


def open_chat(driver: webdriver.Chrome, phone: str, message: str = "", timeout: int = DEFAULT_WAIT):
    url = f"https://web.whatsapp.com/send?phone={phone}"
    if message:
        url += f"&text={quote_plus(message)}"
    driver.get(url)

    wait = WebDriverWait(driver, timeout)
    footer_selectors = [
        "footer div[contenteditable='true']",
        "div[aria-label='Type a message']",
        "div[title='Type a message']",
    ]
    return first_clickable(wait, footer_selectors)


def send_text_message(driver: webdriver.Chrome, phone: str, message: str, timeout: int = DEFAULT_WAIT):
    msg_box = open_chat(driver, phone, message=message, timeout=timeout)
    msg_box.click()
    msg_box.send_keys(Keys.ENTER)

    # Non-blocking fallback: click send only if button is immediately visible.
    send_selectors = [
        "button[data-testid='compose-btn-send']",
        "button[aria-label='Send']",
        "span[data-icon='send']",
    ]
    for selector in send_selectors:
        elements = driver.find_elements(By.CSS_SELECTOR, selector)
        for send_btn in elements:
            if not send_btn.is_displayed():
                continue
            driver.execute_script("arguments[0].click();", send_btn)
            return


def parse_csv_jobs(csv_path: str, status_callback: Optional[Callable[[str], None]] = None) -> List[MessageJob]:
    if not os.path.isfile(csv_path):
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    jobs: List[MessageJob] = []
    with open(csv_path, newline="", encoding="utf-8-sig") as csvfile:
        reader = csv.DictReader(csvfile)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row.")

        for row_idx, row in enumerate(reader, start=2):
            phone = (
                row.get("phone")
                or row.get("Phone")
                or row.get("PHONE")
                or row.get("number")
                or row.get("Number")
            )
            message = row.get("message") or row.get("Message") or row.get("MESSAGE")

            if not phone:
                if status_callback:
                    status_callback(f"Skipping row {row_idx}: missing phone.")
                continue

            if not message or not str(message).strip():
                if status_callback:
                    status_callback(f"Skipping row {row_idx}: missing message.")
                continue

            jobs.append(
                MessageJob(
                    row_number=row_idx,
                    phone=normalize_phone(str(phone)),
                    message=str(message).strip(),
                )
            )

    if not jobs:
        raise ValueError("No valid rows found in CSV. Use columns: phone,message")

    return jobs


def send_jobs(
    csv_path: str,
    wait_time: int = DEFAULT_WAIT,
    per_message_delay: float = DEFAULT_DELAY,
    status_callback: Optional[Callable[[str], None]] = None,
):
    jobs = parse_csv_jobs(csv_path, status_callback=status_callback)
    driver = create_logged_in_driver(wait_time=wait_time, status_callback=status_callback)

    success_count = 0
    failures = []

    try:
        for index, job in enumerate(jobs, start=1):
            label = f"{index}/{len(jobs)}"
            sent = False

            for attempt in range(1, 3):
                try:
                    if not is_driver_alive(driver):
                        if status_callback:
                            status_callback("Browser session lost. Restarting Chrome...")
                        try:
                            driver.quit()
                        except Exception:
                            pass
                        driver = create_logged_in_driver(wait_time=wait_time, status_callback=status_callback)

                    if status_callback:
                        status_callback(
                            f"Sending {label} to {job.phone} (row {job.row_number}) [attempt {attempt}/2]"
                        )
                    send_text_message(driver=driver, phone=job.phone, message=job.message, timeout=wait_time)
                    success_count += 1
                    sent = True
                    if per_message_delay > 0:
                        time.sleep(per_message_delay)
                    break
                except (InvalidSessionIdException, WebDriverException, TimeoutException) as exc:
                    if attempt == 2:
                        failures.append(f"Row {job.row_number} ({job.phone}): {exc}")
                        if status_callback:
                            status_callback(f"Failed {label}: {job.phone}")
                    else:
                        if status_callback:
                            status_callback("Transient browser error. Restarting and retrying this row...")
                        try:
                            driver.quit()
                        except Exception:
                            pass
                        driver = create_logged_in_driver(wait_time=wait_time, status_callback=status_callback)
                except Exception as exc:
                    failures.append(f"Row {job.row_number} ({job.phone}): {exc}")
                    if status_callback:
                        status_callback(f"Failed {label}: {job.phone}")
                    break

            if not sent:
                continue

        if status_callback:
            status_callback(f"Finished. Success: {success_count}, Failed: {len(failures)}")
    finally:
        time.sleep(3)
        driver.quit()

    if failures:
        raise RuntimeError("Some rows failed:\n" + "\n".join(failures))


def run_gui():
    root = tk.Tk()
    root.title("WhatsApp Web CSV Sender")
    root.geometry("620x250")
    root.resizable(False, False)

    selected_file = tk.StringVar()
    status_text = tk.StringVar(value="Select CSV then click Go.")

    def set_status(text: str):
        status_text.set(text)
        root.update_idletasks()

    def choose_file():
        filename = filedialog.askopenfilename(
            title="Select CSV file",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if filename:
            selected_file.set(filename)
            set_status(f"Selected: {os.path.basename(filename)}")

    def send_from_csv():
        csv_path = selected_file.get().strip()
        if not csv_path:
            messagebox.showwarning("No file selected", "Please select a CSV file first.")
            return

        def task():
            try:
                send_button.config(state="disabled")
                choose_button.config(state="disabled")
                set_status("Starting Chrome and loading WhatsApp Web...")
                send_jobs(
                    csv_path,
                    wait_time=DEFAULT_WAIT,
                    per_message_delay=DEFAULT_DELAY,
                    status_callback=set_status,
                )
                messagebox.showinfo("Done", "All rows have been processed.")
            except Exception as exc:
                messagebox.showerror("Error", str(exc))
            finally:
                send_button.config(state="normal")
                choose_button.config(state="normal")

        threading.Thread(target=task, daemon=True).start()

    frame = tk.Frame(root, padx=16, pady=16)
    frame.pack(fill="both", expand=True)

    tk.Label(frame, text="WhatsApp Web CSV Sender", font=("Segoe UI", 14, "bold")).pack(anchor="w")
    tk.Label(frame, text="CSV columns: phone, message").pack(anchor="w", pady=(8, 8))

    file_frame = tk.Frame(frame)
    file_frame.pack(fill="x", pady=6)
    tk.Entry(file_frame, textvariable=selected_file, width=70).pack(side="left", padx=(0, 8), fill="x", expand=True)
    choose_button = tk.Button(file_frame, text="Browse", width=12, command=choose_file)
    choose_button.pack(side="right")

    send_button = tk.Button(frame, text="Go", width=14, command=send_from_csv)
    send_button.pack(pady=8)

    tk.Label(frame, textvariable=status_text, wraplength=580, justify="left").pack(anchor="w", pady=(8, 0))
    tk.Label(
        frame,
        text="If QR appears, scan it first. Keep browser open until process finishes.",
        wraplength=580,
        justify="left",
    ).pack(anchor="w", pady=(14, 0))

    root.mainloop()


def run_cli(args):
    if args.csv:
        send_jobs(args.csv, wait_time=args.wait, per_message_delay=args.delay, status_callback=print)
        return

    if not args.phone or not args.message:
        raise ValueError("CLI mode requires --phone and --message, or use --csv.")

    phone = normalize_phone(args.phone)
    driver = setup_driver()
    try:
        print("Opening WhatsApp Web...")
        wait_for_login(driver, timeout=max(args.wait, 120), status_callback=print)
        send_text_message(driver, phone=phone, message=args.message, timeout=args.wait)
        print("Done.")
    finally:
        time.sleep(3)
        driver.quit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WhatsApp Web automation for text messages via CSV.")
    parser.add_argument("--gui", action="store_true", help="Start GUI mode")
    parser.add_argument("--csv", help="CSV file for bulk sending")
    parser.add_argument("--phone", help="Single target number (international format)")
    parser.add_argument("--message", help="Message text")
    parser.add_argument("--wait", type=int, default=DEFAULT_WAIT, help="Wait timeout in seconds")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Delay between messages in seconds")
    cli_args = parser.parse_args()

    if cli_args.gui or (not cli_args.csv and not cli_args.phone and not cli_args.message):
        run_gui()
    else:
        run_cli(cli_args)
