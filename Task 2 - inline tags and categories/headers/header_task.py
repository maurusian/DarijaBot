#from   pgvbotLib            import *
import pywikibot
from   pywikibot            import textlib
from   pywikibot.exceptions import NoPageError

import re, sys, os, random, json, time
from   datetime             import datetime, timedelta, timezone
from   sys                  import argv
from functools import lru_cache
import sqlite3
from contextlib import closing

print("local path:",os.getcwd())
print("script path:",os.path.dirname(__file__))
print("script name:",os.path.basename(__file__))

local_folder = os.path.dirname(__file__) #os.getcwd()

MAIN_PARAM_PAGE = "ميدياويكي:عطاشة2.1.json"

LAST_RUN_FILE = local_folder+"/last_run.txt"

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LEGACY_DATE_FORMAT = "%Y-%m-%d %H:%M"
INITIAL_LOOKBACK_HOURS = 24

RECENT_LOG_FILE = local_folder+"/recent_log.txt"
RECENT_LOG_RESET_FILE = local_folder+"/recent_log_last_reset.txt"
RECENT_LOG_RESET_DAYS = 7

FAILED_SAVE_FILE = local_folder+"/failed_saves.txt"
SAVE_FAILURE_ALERT_THRESHOLD = 3

BOT_CREATED_CATEGORY = "تصنيف:مقالات زادهوم داريجابوت"
BOT_ARTICLE_RECHECK_FILE = local_folder+"/bot_article_last_recheck.txt"
BOT_ARTICLE_RECHECK_DAYS = 7

JOB_ID_MSG_PART = "نمرة د دّوزة {}"

LOCAL_LOG = local_folder+"/task2.log"



################## Copied functions for Toolforge ####################
ARTICLE_NAMESPACE = 0
IGNORE_LIST = ['الصفحة اللولا'] #list of pages to be completely ignored by the bot, for all tasks
PAGE_TYPE_IGNORE_LIST = ['موضيل','تصنيف','ويكيپيديا','إدارة','قيسارية','لمداكرة د قيسارية','خدايمي','لمداكرة د لخدايمي','لمداكرة د ويكيپيديا','مداكرة','لمداكرة د تصنيف','لمداكرة د لموضيل'] #list of page types to be completely ignored by the bot, for all tasks
DISAMB_TAG = u"{{توضيح}}" #tag for disambiguation page
SPACE = " "

def validate_page(page):
    """
    Verifies if a page is valid for treatment
    or not. For now, only content pages are
    valid for treatment
    """
    try:
        if page.title() in IGNORE_LIST or page.isRedirectPage() or DISAMB_TAG in page.text or page.text is None or page.text == "":
            return False
    except pywikibot.exceptions.NoPageError:
        return False


    page_double_dot_parts = page.title().split(':')
    
    if len(page_double_dot_parts) == 1: #for now only content pages
        return True
    elif len(page_double_dot_parts) > 1 and page_double_dot_parts[0] not in PAGE_TYPE_IGNORE_LIST:
        return True
    return False


################## Get parameters ####################

def get_main_task_params():
    """
    Load parameters for DarijaBot Task 2.1.
    """
    param_page = pywikibot.Page(site,MAIN_PARAM_PAGE)

    pjason = json.loads(param_page.text)

    return pjason

site = pywikibot.Site()
site.throttle.maxdelay = 0
site.login()


pjason = get_main_task_params()

################ End get parameters ##################

def print_to_console_and_log(MSG):
    MESSAGE = MSG+'\n'
    with open(LOCAL_LOG,'a',encoding="utf-8") as log:
        log.write(MESSAGE)
    print(MSG)

def get_last_run_datetime():
    if not os.path.exists(LAST_RUN_FILE):
        return None

    with open(LAST_RUN_FILE,'r') as f:
        datetime_str = f.read().strip()

    if not datetime_str:
        return None

    for date_format in (DATE_FORMAT, LEGACY_DATE_FORMAT):
        try:
            parsed = datetime.strptime(datetime_str, date_format).replace(
                tzinfo=timezone.utc
            )
            return pywikibot.Timestamp.fromtimestamp(parsed.timestamp(), timezone.utc)
        except ValueError:
            pass
    raise ValueError(f"Invalid timestamp in {LAST_RUN_FILE}: {datetime_str!r}")

def write_run_time(run_time):
    """Atomically advance the recent-changes checkpoint."""
    temporary_file = LAST_RUN_FILE + ".tmp"
    with open(temporary_file, 'w', encoding='utf-8') as f:
        f.write(run_time.astimezone(timezone.utc).strftime(DATE_FORMAT))
    os.replace(temporary_file, LAST_RUN_FILE)

def load_failed_saves():
    if not os.path.exists(FAILED_SAVE_FILE):
        return set()
    with open(FAILED_SAVE_FILE, 'r', encoding='utf-8') as f:
        return {title.strip() for title in f if title.strip()}

def write_failed_saves(titles):
    """Atomically persist pages whose saves must be retried."""
    temporary_file = FAILED_SAVE_FILE + ".tmp"
    with open(temporary_file, 'w', encoding='utf-8') as f:
        for title in sorted(titles):
            f.write(title + '\n')
    os.replace(temporary_file, FAILED_SAVE_FILE)

def bot_article_recheck_is_due(now=None):
    current_time = time.time() if now is None else now
    try:
        with open(BOT_ARTICLE_RECHECK_FILE, 'r', encoding='utf-8') as f:
            last_recheck = float(f.read().strip())
    except (OSError, ValueError):
        return True
    return current_time - last_recheck >= BOT_ARTICLE_RECHECK_DAYS * 24 * 3600

def write_bot_article_recheck_time(recheck_time=None):
    current_time = time.time() if recheck_time is None else recheck_time
    temporary_file = BOT_ARTICLE_RECHECK_FILE + '.tmp'
    with open(temporary_file, 'w', encoding='utf-8') as f:
        f.write(str(current_time))
    os.replace(temporary_file, BOT_ARTICLE_RECHECK_FILE)

def get_time_string():
    raw_time = pywikibot.Timestamp.now(tz=timezone.utc)
    #utc_time = datetime.now(tz=timezone.utc)
    raw_time_parts = str(raw_time).split('T')
    date_parts = raw_time_parts[0].split('-')
    return " "+raw_time_parts[1][:-4]+"، "+date_parts[2]+" "+MONTHS[int(date_parts[1])-1]["ary_name"]+" "+date_parts[0]+" (UTC)"

def load_pages_in_log():
    if not os.path.exists(RECENT_LOG_FILE):
        return []
    with open(RECENT_LOG_FILE,'r',encoding='utf-8') as f:
        page_name_list = f.read().strip().splitlines()
    
    for i in range(len(page_name_list)):
        page_name_list[i] = page_name_list[i].strip()
    
    return page_name_list

def get_final_target(page):
    temp = page
    while temp.isRedirectPage():
        try:
            target_title = temp.text.strip().split('[[')[1].strip()[:-2]
            temp = pywikibot.Page(site,target_title)
        except:
            with open(LOCAL_LOG,'a') as log:
                log.write("Error: "+str(sys.exc_info())+'\n')
    return temp


def reset_recent_log_if_due(now=None):
    """Empty the full-run page log once per reset interval.

    A separate timestamp is necessary because appending page titles continually
    refreshes the log file's modification time.
    """
    current_time = time.time() if now is None else now
    last_reset = None

    if os.path.exists(RECENT_LOG_RESET_FILE):
        try:
            with open(RECENT_LOG_RESET_FILE, 'r', encoding='utf-8') as f:
                last_reset = float(f.read().strip())
        except (OSError, ValueError):
            pass

    reset_interval = RECENT_LOG_RESET_DAYS * 24 * 3600
    reset_due = last_reset is None or current_time - last_reset >= reset_interval
    if not reset_due:
        return False

    log_temporary_file = RECENT_LOG_FILE + '.tmp'
    with open(log_temporary_file, 'w', encoding='utf-8'):
        pass
    os.replace(log_temporary_file, RECENT_LOG_FILE)

    reset_temporary_file = RECENT_LOG_RESET_FILE + '.tmp'
    with open(reset_temporary_file, 'w', encoding='utf-8') as f:
        f.write(str(current_time))
    os.replace(reset_temporary_file, RECENT_LOG_RESET_FILE)
    print_to_console_and_log(f'{RECENT_LOG_FILE} reset after weekly interval.')
    return True

#List of subprograms
##Help functions
##No category tag
##No backlinks tag
##Deadend tag
##No sources tag
##Empty paragraph tag
##Good start tag
##Good article tag
##Excellent article tag


##############################################Help functions##############################################
###Tags
INFOBOX_TAG_PATTERN = r"{{معلومات\s+\w+(?:\s+\w+)*(?:\s*[\n|}]?\s*)"
INFOBOX_TAG_PATTERN2 = r"{{صندوق\s+معلومات\s+\w+(?:\s+\w+)*(?:\s*[\n|}]?\s*)"
#r"{{صندوق\s+معلومات\s*\w+(?:\s+\w+)*(?:\s*[\n|}]?\s*)"
#r"{{صندوق\s+معلومات\s*\w+(?:\s+\w+)*(?:\s*[\n|}]?\s*)"
DATABOX = "{{Databox}}"
DATABOX2 = "{{داطابوكس}}"

TEMPLATE_NS = "موضيل"

###Functions
def word_count(text):
    return len(text.split())

def has_infobox_tag(page):
    regexp = re.compile(INFOBOX_TAG_PATTERN)
    if regexp.search(page.text):
        return True

    if DATABOX in page.text or DATABOX2 in page.text:
        return True
    return False

def get_commons_category(text):
    COMMONS_CAT_TAG_PART = "{{Commons category|"

    if COMMONS_CAT_TAG_PART in text:
        text_parts = text.split(COMMONS_CAT_TAG_PART)
        commons_cat = text_parts[-1].split('}}')[0]
        return commons_cat
    else:
        return None

def get_infobox_template_page(text):
    regexp = re.compile(INFOBOX_TAG_PATTERN)
    m = regexp.search(text)
    if m:
        #return m.group(0)
        return TEMPLATE_NS+":"+str(m.group(0)).split("|")[0].replace("{","").replace("}","")
    else:
        regexp = re.compile(INFOBOX_TAG_PATTERN2)
        m = regexp.search(text)
        if m:
            #return m.group(0)
            return TEMPLATE_NS+":"+str(m.group(0)).split("|")[0].replace("{","").replace("}","")

def random_n_digit_integer(n):
    if n <= 0:
        raise ValueError("n must be a positive integer")

    lower_limit = 10 ** (n - 1)
    upper_limit = (10 ** n) - 1

    return random.randint(lower_limit, upper_limit)

def year_based_integer():
    current_year = datetime.now().year

    if current_year < 2023:
        raise ValueError("Year must be greater than or equal to 2023")

    return 5 + (current_year - 2023)


def get_final_redirect_target(page):
    """
    Given a Pywikibot page object, returns the final target of the page's redirect chain,
    or the page itself if it is not a redirect page.
    """
    seen = set()
    while page.isRedirectPage():
        if page in seen:
            raise pywikibot.exceptions.CircularRedirectError(page)
        seen.add(page)
        page = page.getRedirectTarget()
    return page


##############################################No category tag treatment##############################################
###Tags
NO_CATEGORY_TAG = pjason["JOBS"]["NoCategoryTag"]["TAGCODE"] #"{{مقالة ما مصنفاش}}"
CATEGORY_ISSUE_RGX = r"{{مقالة خاصها تقاد\|.+مامصنفاش.+}}"

###Save messages
ADD_NO_CAT_TAG_MESSAGE = pjason["JOBS"]["NoCategoryTag"]["ADD_SAVE_MESSAGE"] #'طاڭ ديال "مقالة مامصنفاش" تزاد.'
REMOVE_NO_CAT_TAG_MESSAGE = pjason["JOBS"]["NoCategoryTag"]["RMV_SAVE_MESSAGE"] #'طاڭ ديال "مقالة مامصنفاش" تحيّد.'

###Functions

def is_category_hidden(category):
    #site = pywikibot.Site()
    #category = pywikibot.Category(site, category_name)

    #print(category.categoryinfo)
    
    if 'hidden' in category.categoryinfo.keys():
        return True
    
    return False

def hasExplicitCategory(page):
    len_cat = len(list(page.categories()))
    if len_cat==0:
        #print("page has "+str(len_cat)+" categories")
        return False
    i = 0
    for category in page.categories():
        i+=1
        if str(category.title()).strip() in page.text and not is_category_hidden(category): # if there's a cat that's explicit and not hidden
            #print("found "+str(i)+" categories so far")
            return True
    #print("found "+str(i)+" categories (final)")
    return False

def setNoCategoryTag(page,text,MESSAGE):
    #print("checking category tag")
    regexp = re.compile(CATEGORY_ISSUE_RGX,flags=re.DOTALL)
    if not hasExplicitCategory(page):
        if NO_CATEGORY_TAG not in text and not regexp.search(text):
            #print("Adding NO_CATEGORY_TAG")
            text = NO_CATEGORY_TAG+'\n'+text
            MESSAGE+=ADD_NO_CAT_TAG_MESSAGE+SPACE
    else:
        if NO_CATEGORY_TAG in text or regexp.search(text):
            #print("Removing NO_CATEGORY_TAG")
            text = text.replace(NO_CATEGORY_TAG,'')
            MESSAGE+=REMOVE_NO_CAT_TAG_MESSAGE+SPACE

    return text,MESSAGE


##############################################No backlinks tag treatment##############################################
###Tags
ORPHANED_PAGE_TAG = pjason["JOBS"]["NoBacklinkTag"]["TAGCODE"] #"{{مقالة مقطوعة من شجرة}}"
ORPHANED_ISSUE_RGX = r"{{مقالة خاصها تقاد\|.+مقطوعة.+}}"

###Save messages
ADD_ORPHAN_TAG_MESSAGE = pjason["JOBS"]["NoBacklinkTag"]["ADD_SAVE_MESSAGE"] #'طاڭ ديال "مقطوعة من شجرة" تزاد.'
REMOVE_ORPHAN_TAG_MESSAGE = pjason["JOBS"]["NoBacklinkTag"]["RMV_SAVE_MESSAGE"] #'طاڭ ديال "مقطوعة من شجرة" تحيّد.'

###Functions
def setNoBacklinkTag(page,text,MESSAGE):
    should_add_orphan_tag = True
    links =  page.backlinks()
    regexp = re.compile(ORPHANED_ISSUE_RGX,flags=re.DOTALL)
    for link in links:
        if validate_page(link):
            should_add_orphan_tag = False
            break
    if should_add_orphan_tag:
        if ORPHANED_PAGE_TAG not in text and not regexp.search(text):
            text = ORPHANED_PAGE_TAG+'\n'+text
            MESSAGE+=ADD_ORPHAN_TAG_MESSAGE+SPACE
    else:
        if ORPHANED_PAGE_TAG in text or regexp.search(text):
            text = text.replace(ORPHANED_PAGE_TAG,'')
            MESSAGE+=REMOVE_ORPHAN_TAG_MESSAGE+SPACE
    return text,MESSAGE


##############################################Deadend tag##############################################
###Tags
CUL_DE_SAC_TAG = pjason["JOBS"]["setNoOutLinkTag"]["TAGCODE"] #"{{مقالة زنقة ماكاتخرجش}}"
OUTLINK_PATTERN = r'\[\[.+?\]\]'
CUL_DE_SAC_ISSUE_RGX = r"{{مقالة خاصها تقاد\|.+ماكاتخرجش.+}}"

###Save messages
ADD_DEADEND_TAG_MESSAGE = pjason["JOBS"]["setNoOutLinkTag"]["ADD_SAVE_MESSAGE"] #"طّاڭ ديال زنقة ماكاتخرجش تزاد"
REMOVE_DEADEND_TAG_MESSAGE = pjason["JOBS"]["setNoOutLinkTag"]["RMV_SAVE_MESSAGE"] #"طّاڭ ديال زنقة ماكاتخرجش تحيد"

###Functions
def setNoOutLinkTag(page,text,MESSAGE):
    print("setNoOutLinkTag")
    has_deadend_tag = CUL_DE_SAC_TAG in text
    has_outlink = False
    regexp = re.compile(CUL_DE_SAC_ISSUE_RGX,flags=re.DOTALL)
    for link in re.findall(OUTLINK_PATTERN, remove_comments(text)):
        title = link[2:-2].split('|')[0].split('#')[0].strip()
        if not title:
            continue
        try:
            target = get_final_redirect_target(pywikibot.Page(site, title))
            if (target.site == site and target.namespace() == ARTICLE_NAMESPACE
                    and target != page and validate_page(target)):
                has_outlink = True
                break
        except (NoPageError, pywikibot.exceptions.InvalidTitleError,
                pywikibot.exceptions.CircularRedirectError):
            continue

    if has_deadend_tag and has_outlink:
        text = text.replace(CUL_DE_SAC_TAG,'').strip()
        MESSAGE += REMOVE_DEADEND_TAG_MESSAGE+SPACE
    elif not has_deadend_tag and not regexp.search(text) and not has_outlink:
        text = CUL_DE_SAC_TAG + "\n" + text
        MESSAGE += ADD_DEADEND_TAG_MESSAGE+SPACE
    return text,MESSAGE

##############################################Bot Article tag##############################################
###Tags
BOT_ARTICLE_TAG = pjason["JOBS"]["BotArticleTag"]["TAGCODE"]

###Save messages
ADD_BOT_ARTICLE_TAG_MESSAGE = pjason["JOBS"]["BotArticleTag"]["ADD_SAVE_MESSAGE"]
REMOVE_BOT_ARTICLE_TAG_MESSAGE = pjason["JOBS"]["BotArticleTag"]["RMV_SAVE_MESSAGE"]

BOT_LIST = ['AmgharBot', 'DarijaBot', 'InternetArchiveBot','MediaWiki default'
            ,'MediaWiki message delivery','MenoBot','PGVBot','Sa7bot','TohaomgBot'
            ,'BotFunast']

###Functions    

# Helper function to check if a user is a bot based on the "bot" flag or the bot_list
USER_LOG = os.path.join(local_folder, 'user_groups.sqlite3')
user_db = None


def prepare_user_log(db, now):
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, groups_json TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS reset_time (stamp REAL)')
        row = db.execute('SELECT stamp FROM reset_time').fetchone()
        if not row or now - row[0] >= 7 * 86400:
            db.execute('DELETE FROM users')
            db.execute('DELETE FROM reset_time')
            db.execute('INSERT INTO reset_time VALUES (?)', (now,))
    user_groups.cache_clear()


@lru_cache(maxsize=4096)
def user_groups(username):
    if not username:
        return frozenset()
    if user_db is not None:
        row = user_db.execute('SELECT groups_json FROM users WHERE name=?', (username,)).fetchone()
        if row:
            return frozenset(json.loads(row[0]))
    groups = frozenset(pywikibot.User(site, username).groups())
    if user_db is not None:
        with user_db:
            user_db.execute('INSERT OR REPLACE INTO users VALUES (?, ?)',
                            (username, json.dumps(sorted(groups))))
    return groups


def is_bot(user):
    return user in BOT_LIST or 'bot' in user_groups(user)


def is_created_by_bot(page):
    first = next(iter(page.revisions(reverse=True, total=1)), None)
    return bool(first and is_bot(first.user))


def is_human_edits_sum_exceed_1000_bytes(page):
    total_bytes = 0
    previous_size = 0
    for revision in page.revisions(reverse=True):
        if revision.size > previous_size and not is_bot(revision.user):
            total_bytes += revision.size - previous_size
            if total_bytes > 1000:
                return True
        previous_size = revision.size
    return False


def filtered_revision_size(page, revid):
    # getOldVersion caches full text on its Page. Discard that page after use.
    snapshot = pywikibot.Page(page.site, page.title())
    content = textlib.removeDisabledParts(snapshot.getOldVersion(revid))
    return len(content.encode('utf-8'))


def is_human_pure_text_sum_exceed_1000_bytes(page):
    total = 0
    last_id, last_size = 0, 0
    for revision in page.revisions(reverse=True):
        if is_bot(revision.user):
            continue
        if revision.parentid != last_id:
            last_size = filtered_revision_size(page, revision.parentid) if revision.parentid else 0
        size = filtered_revision_size(page, revision.revid)
        total += max(0, size - last_size)
        if total > 1000:
            return True
        last_id, last_size = revision.revid, size
    return False


def isBotArticle(page):
    return is_created_by_bot(page) and not (
        is_human_edits_sum_exceed_1000_bytes(page)
        and is_human_pure_text_sum_exceed_1000_bytes(page)
    )

MOROCCAN_MONTHS = (
    'يناير', 'فبراير', 'مارس', 'أبريل', 'ماي', 'يونيو',
    'يوليوز', 'غشت', 'شتنبر', 'أكتوبر', 'نونبر', 'دجنبر',
)
UNREVIEWED_PATTERN = re.compile(r'\{\{\s*مقال[ _]+مامراجعش\s*(?:\||\}\})')
UNREVIEWED_TEMPLATE = re.compile(r'\{\{\s*مقال[ _]+مامراجعش\s*(?:\|[^{}]*)?\}\}(?:[ \t]*\n)?')
BOT_TAG_PATTERN = re.compile(
    r'\{\{\s*' + re.escape(BOT_ARTICLE_TAG[2:-2].strip()).replace(r'\ ', '[ _]+')
    + r'\s*(?:\|[^{}]*)?\}\}'
)


def has_bot_tag(text):
    return BOT_TAG_PATTERN.search(textlib.removeDisabledParts(text, tags=['comment', 'nowiki']))


def is_experienced_editor(username):
    return bool({'sysop', 'patroller'}.intersection(user_groups(username)))


def setUnreviewedTag(page, text, message):
    if (page.namespace() != ARTICLE_NAMESPACE or has_bot_tag(text)
            or UNREVIEWED_PATTERN.search(remove_comments(text))):
        return text, message

    # Read oldest first so creation never contributes and we can stop at 500.
    history = iter(page.revisions(reverse=True))
    creation = next(history, None)
    if creation is None or creation.parentid or is_experienced_editor(creation.user):
        return text, message
    previous = creation
    reviewed_bytes = 0
    for revision in history:
        if revision.parentid != previous.revid:
            return text, message  # Incomplete history cannot establish the delta.
        delta = abs(revision.size - previous.size)
        if delta and is_experienced_editor(revision.user):
            reviewed_bytes += delta
            if reviewed_bytes >= 500:
                return text, message
        previous = revision

    created = creation.timestamp
    date = f'{MOROCCAN_MONTHS[created.month - 1]} {created.year}'
    return '{{مقال مامراجعش|date=' + date + '}}\n' + text, message + 'طّاڭ ديال مقال مامراجعش تزاد '


def setBotArticleTag(page,text,MESSAGE):

    tagged = has_bot_tag(text)
    if isBotArticle(page):
        cleaned = textlib.replaceExcept(text, UNREVIEWED_TEMPLATE, '', ['comment', 'nowiki'])
        if cleaned != text:
            MESSAGE += 'طّاڭ ديال مقال مامراجعش تحيّد '
            text = cleaned
        if not tagged:
            text = BOT_ARTICLE_TAG+'\n'+text
            MESSAGE += ADD_BOT_ARTICLE_TAG_MESSAGE+SPACE
    elif tagged:
        text = textlib.replaceExcept(text, BOT_TAG_PATTERN, '', ['comment', 'nowiki']).strip()
        MESSAGE += REMOVE_BOT_ARTICLE_TAG_MESSAGE+SPACE
    
    return text,MESSAGE

##############################################No sources tag##############################################
###Tags
json_source_proc = pjason["JOBS"]["NoSourceTag"]["TAGCODE"]
func = pjason["JOBS"]["NoSourceTag"]["SETFUNC"] #json_source_proc["SETFUNC"]
NO_SOURCES_ON_PAGE_TAG = pjason["JOBS"]["NoSourceTag"]["TAGCODE"] #json_source_proc["TAGCODE"]
SOURCE_TAG_EXCEPTION_CAT = pjason["JOBS"]["NoSourceTag"]["TAG_EXCEPTION_CAT"] #json_source_proc["TAG_EXCEPTION_CAT"]

###Save messages
ADD_NO_SOURCE_TAG_MESSAGE = pjason["JOBS"]["NoSourceTag"]["ADD_SAVE_MESSAGE"] #json_source_proc["ADD_SAVE_MESSAGE"]
REMOVE_NO_SOURCE_TAG_MESSAGE = pjason["JOBS"]["NoSourceTag"]["RMV_SAVE_MESSAGE"] #json_source_proc["RMV_SAVE_MESSAGE"]

###Regex and regex-like
#SOURCE_EXIST_PATTERN = r"ref.+?/ref" #probably not needed
#REF_TAG = "<ref" #probably not needed
NO_SOURCES_ISSUE_RGX = (r"{{" + pjason["JOBS"]["NoSourceTag"]["GENERIC_FIX_ART_TAG_NAME"]
                        + r"\|.+" + pjason["JOBS"]["NoSourceTag"]["RELATED_ARY_NAME_STR"]
                        + r".+}}")
SOURCE_PATTERN = r"<ref[^>]*>"
SRC_SFN_PATTERN = r"\{\{[Ss]fn\|([^}|]+)(\|[^}|]+)*\}\}" #matches {{sfn}} tag with parameters


######Functions
def has_sources(text):
    source_patterns = [SOURCE_PATTERN, SRC_SFN_PATTERN] #, r"{{\s*cite", r"{{\s*cite"]
    for pattern in source_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False

def find_template_sources(text):
    templates = textlib.extract_templates_and_params(text)
    
    for template_name, params in templates:
        template_page = pywikibot.Page(site, f"Template:{template_name}")
        
        try:
            template_text = template_page.get()
        except pywikibot.exceptions.NoPageError:
            continue
        except pywikibot.exceptions.IsRedirectPageError:
            template_text =  template_page.getRedirectTarget().get()
        
        if has_sources(template_text):
            return True

    return False

def setNoSourceTag(page,text,MESSAGE):
    #print(setNoSourceTag)
    has_no_source_tag = False
    regexp = re.compile(NO_SOURCES_ISSUE_RGX,flags=re.DOTALL)
    if NO_SOURCES_ON_PAGE_TAG in text or regexp.search(text):
        has_no_source_tag = True
    
    cats = page.categories()
    is_source_exp_page = False
    for cat in cats:
        if cat.title() in SOURCE_TAG_EXCEPTION_CAT:
            is_source_exp_page = True
            break
    
    #sources = re.findall(SOURCE_EXIST_PATTERN,page.text) #probably not needed

    if (not has_sources(text) and not find_template_sources(text) and not is_source_exp_page) and not has_no_source_tag:
        text = NO_SOURCES_ON_PAGE_TAG + '\n' + text
        MESSAGE += ADD_NO_SOURCE_TAG_MESSAGE+SPACE
    elif (has_sources(text) or find_template_sources(text) or is_source_exp_page) and has_no_source_tag:
        text = text.replace(NO_SOURCES_ON_PAGE_TAG,'').strip()
        MESSAGE += REMOVE_NO_SOURCE_TAG_MESSAGE+SPACE
    return text,MESSAGE


##############################################Empty paragraph tag##############################################
###Tags
EMPTY_PARAGRAPH_TAG = "{{فقرة مازالا خاوية ولا ناقصة}}"
EMPTY_PARAGRAPH_PATTERN1 = r"==.+==[\n\s]+(?===\s|$)"
EMPTY_PARAGRAPH_PATTERN2 = r"===.+===[\n\s]+(?====\s|$)"

###Save messages
ADD_EMPTY_PARAGRAPH_TAG_MESSAGE = "طّاڭ ديال فقرة خاوية تزاد"

###Functions
def setEmptyParagraphTag(page,text,MESSAGE):
    #print("checking empty paragraph tag")
    #treating case 1
    titles = re.findall(EMPTY_PARAGRAPH_PATTERN1,text)
    #print("found "+str(len(titles))+" empty paragraphs")
    temp = text
    for title in titles:
        temp = re.sub(title.strip(),title.strip()+'\n'+EMPTY_PARAGRAPH_TAG,temp)
    #treating case 2
    titles = re.findall(EMPTY_PARAGRAPH_PATTERN2,temp)
    #print("found "+str(len(titles))+" empty paragraphs")
    for title in titles:
        temp = re.sub(title.strip(),title.strip()+'\n'+EMPTY_PARAGRAPH_TAG,temp)
        
    if temp != text:
        text = temp
        MESSAGE += ADD_EMPTY_PARAGRAPH_TAG_MESSAGE+SPACE
    return text,MESSAGE

##############################################Transfer category##############################################
###Tags


###Save messages
REDIR_CAT_ADD_MESSAGE = "تصنيف د تّحويلات تزاد"

###Functions
def add_redirect_cat(page,text,MESSAGE):
    if REDIRECT_PAGE_CAT_CODE not in text:
        text+='\n\n'+REDIRECT_PAGE_CAT_CODE
        MESSAGE +=REDIR_CAT_ADD_MESSAGE+SPACE
    return text,MESSAGE

##############################################Missing pictures tag##########################################
###Tags and search string segmemts
picture_json_source_proc = pjason["JOBS"]["NoPicturetag"]["TAGCODE"]
PICTURE_MISSING_TAG         = "{{مقالة ناقصينها تصاور|{parameter}}}"
PICTURE_MISSING_TAG_PATTERN = r"{{مقالة ناقصينها تصاور\|.*?}}"
PICTURE_MISSING_TAG_PART    = "{{مقالة ناقصينها تصاور"
PIC_REGEX                   = r"{{معلومات.+\|صورة=.+\..+}}"
PIC_REGEX2                  = r"{{معلومات.+\|الصورة=.+\..+}}"
PIC_REGEX3                  = r"{{معلومات.+\|تصويرة=.+\..+}}"
PICTURE_PROPERTIES = ["P15","P18","P154","P41","P94","P158","P2176","P8592","P948","P8224","P1846"]
PIC_EXCEPTION_CAT_LIST = pjason["JOBS"]["NoPicturetag"]["TAG_EXCEPTION_CAT"] #picture_json_source_proc["TAG_EXCEPTION_CAT"]
#INFOBOX_TAG_PART = "{{معلومات"

GALLERY_PART_DICT = {'en':'<gallery'
                    ,'fr':'{{Gallery'
                    ,'ar':'<gallery'}
FILE_PART_DICT = {'en':'[[File:'
                 ,'fr':'[[Fichier:'
                 ,'ar':'[[ملف:'
                 ,'ary':'[[فيشي:'}
CITY_INFOBOX_TAG_PART = "{{معلومات مدينة"

###Save messages
ADD_PICTURE_MISSING_TAG = pjason["JOBS"]["NoPicturetag"]["ADD_SAVE_MESSAGE"] #picture_json_source_proc["ADD_SAVE_MESSAGE"]
RMV_PICTURE_MISSING_TAG = pjason["JOBS"]["NoPicturetag"]["RMV_SAVE_MESSAGE"] #picture_json_source_proc["RMV_SAVE_MESSAGE"]

###Functions

def has_rendered_page_image(page):
    """Return whether MediaWiki selected an image rendered on the page.

    This includes images supplied to an infobox indirectly by Wikidata/Lua,
    which cannot be detected reliably by inspecting the article wikitext or
    searching the infobox template source for property IDs.
    """
    return page.page_image() is not None

def remove_comments(text):
    """Remove commented-out sections from wiki text."""
    return re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)

def has_pictures(text):
    #text = remove_comments(page.text)
    if any(ext in text.lower() for ext in ['.jpg', '.jpeg', '.png', '.gif', '.svg','.webp','.webm','.ogg','.tif']) and any(file_str in text.lower() for file_str in ['file:','فيشي:','ملف:']):
        return True
    if '<gallery' in text.lower():
        return True
    
    return False

def is_in_exception_list(page,text):
    #rudimentary method for now
    for cat in PIC_EXCEPTION_CAT_LIST:
        if cat in text:
            return True

    return False


def get_image_properties_from_wikidata(item):
    #print("getting image properties")
    image_properties = []

    item_dict = item.get()

    if "claims" in item_dict.keys():
        item_claims = item_dict["claims"]
        #print(item_claims)
        for image_property in PICTURE_PROPERTIES:
            if image_property in item_claims.keys():
                #print(image_property)
                image_properties.append(image_property)

    return image_properties

def is_image_property_used_in_infobox(text, image_properties):
    #print("is_image_property_used_in_infobox")
    print("is_image_property_used_in_infobox")
    infobox_template_page = get_infobox_template_page(text)

    #print(infobox_template_page)
    
    if infobox_template_page:
        infobox_template = get_final_redirect_target(pywikibot.Page(site, infobox_template_page))

        #print(infobox_template)

        for image_property in image_properties:
            if image_property in infobox_template.text:
                #print(image_property)
                return True

    return False

def setNoPicturetag(page,text,MESSAGE):
    print("checking picture tag")
    has_picture = False
    has_picture_missing_tag = False
    add_picture_tag = False
    picture = ""
    commons_cat = get_commons_category(text)
    #regexp = re.compile(PIC_REGEX,flags=re.DOTALL)
    #regexp2 = re.compile(PIC_REGEX2,flags=re.DOTALL)
    #regexp3 = re.compile(PIC_REGEX3,flags=re.DOTALL)

    
    has_picture = has_pictures(text) or has_rendered_page_image(page)

    print(f"has_picture: {has_picture}")
    
    if PICTURE_MISSING_TAG_PART in text:
        #print("Has picture missing tag")
        has_picture_missing_tag = True


    if not has_picture:
        
        #print("treating article that has no picture "+str(page.title()))
        try:
            item = pywikibot.ItemPage.fromPage(page)
            image_properties = get_image_properties_from_wikidata(item)

            #print((len(image_properties)>0))
            #print((is_image_property_used_in_infobox(page, image_properties)))
            if len(image_properties)>0 and (is_image_property_used_in_infobox(text, image_properties) or DATABOX in text or DATABOX2 in text):
                #print("has a picture in infobox")
                has_picture = True
                #add_picture_tag = False
            else:
                if CITY_INFOBOX_TAG_PART in text:
                    add_picture_tag = True
                
                for lang in ['en', 'ar', 'fr']:
                    if lang + 'wiki' in item.sitelinks.keys():
                        site_lang = pywikibot.Site(lang, 'wikipedia')
                        title_lang = str(item.sitelinks[lang + 'wiki'])[2:-2]
                        page_lang = pywikibot.Page(site_lang, title_lang)

                        if FILE_PART_DICT[lang] in page_lang.text or GALLERY_PART_DICT[lang] in page_lang.text:
                            add_picture_tag = True
                            break


        except NoPageError:
            add_picture_tag = False

        #check commons catagory tag
        commons_cat = get_commons_category(text)
        if commons_cat is not None:
            add_picture_tag = True
            picture = "Category:"+commons_cat.replace(' ','_')
    
    if is_in_exception_list(page,text):
        add_picture_tag = False
    
    if has_picture and has_picture_missing_tag:
        #print("removing tag")
        text = re.sub(PICTURE_MISSING_TAG_PATTERN,'',text).strip()
        MESSAGE +=RMV_PICTURE_MISSING_TAG+SPACE
    elif not has_picture and not has_picture_missing_tag and add_picture_tag:
        #print("add tag")
        text = PICTURE_MISSING_TAG.replace('{parameter}',picture)+'\n'+text
        MESSAGE +=ADD_PICTURE_MISSING_TAG+SPACE
    """
    else:
        print("no change")
    """
    return text,MESSAGE


##############################################Needs more work tag##############################################
###Tags
NEED_MORE_WORK_TAG = "{{مقالة خاصها تقاد}}"
need_more_work_tag_part = "{{مقالة خاصها تقاد"
TAG_PROBLEM_NAME_DICT = {EMPTY_PARAGRAPH_TAG:"فقرة خاوية ؤلا ناقصة"
                        ,NO_SOURCES_ON_PAGE_TAG:"ناقصين لمصادر"
                        ,CUL_DE_SAC_TAG:"زنقة ماكاتخرجش"
                        ,ORPHANED_PAGE_TAG:"مقطوعة من شجرة"
                        ,NO_CATEGORY_TAG:"ناقصين تصنيفات"
                        }
#WIKIBIDIAS = {"ويكيبيديا","ويكبيديا","ويكبديا","ويكيبديا"}

###Save messages
NEED_MORE_WORK_ADD_MSG = "طّاڭ ديال مقالة خاصها تقاد تزاد"
#NEED_MORE_WORK_RMV_MSG = ""

def get_problems(text):
    """
    Returns the list of problems in a page text,
    e.g. missing sources, deadend page, etc.
    """

    problems = []

    """
    if EMPTY_PARAGRAPH_TAG in text:
        problems.append(EMPTY_PARAGRAPH_TAG)
    """
    
    if NO_SOURCES_ON_PAGE_TAG in text:
        problems.append(NO_SOURCES_ON_PAGE_TAG)

    if CUL_DE_SAC_TAG in text:
        problems.append(CUL_DE_SAC_TAG)

    if ORPHANED_PAGE_TAG in text:
        problems.append(ORPHANED_PAGE_TAG)

    if NO_CATEGORY_TAG in text:
        problems.append(NO_CATEGORY_TAG)

    return problems

###Functions
def add_smth_not_right_tag(page,text,MESSAGE):
    #print("checking wikidata tag")
    has_need_more_work_tag = False
    add_need_more_work_tag = False
    problems = get_problems(text)
    if NEED_MORE_WORK_TAG in text:
        if len(problems)>1:
            problem_statements = [TAG_PROBLEM_NAME_DICT[x] for x in problems]
            text = text.replace(NEED_MORE_WORK_TAG,need_more_work_tag_part+"|problems="+'، '.join(problem_statements)+"}}")
            for problem in problems:
                text = text.replace(problem,"")
            MESSAGE+=NEED_MORE_WORK_ADD_MSG
    else:
        if len(problems)>2:
            problem_statements = [TAG_PROBLEM_NAME_DICT[x] for x in problems]
            text = need_more_work_tag_part+"|problems="+'، '.join(problem_statements)+"}}\n"+text
            for problem in problems:
                text = text.replace(problem,"")
            MESSAGE+=NEED_MORE_WORK_ADD_MSG

    return text,MESSAGE
    

##############################################Good start tag##############################################
###Tags


###Save messages


###Functions


##############################################Suggest Good article tag##############################################
###Tags


###Save messages


###Functions


##############################################Suggest Excellent article tag##############################################
###Tags


###Save messages


###Functions





##############################################MAIN PROGRAM##############################################

#site = pywikibot.Site()

RECHECK_CURSOR = os.path.join(local_folder, 'bot_article_cursor.json')
RECHECK_BATCH_SIZE = 100
RECHECK_BUDGET_MINUTES = int(os.environ.get('RECHECK_BUDGET_MINUTES', '45'))


def scheduled_pages(failed_saves, end):
    deadline = time.monotonic() + RECHECK_BUDGET_MINUTES * 60
    start = get_last_run_datetime()
    if start is None:
        start = end - timedelta(hours=INITIAL_LOOKBACK_HOURS)
    print_to_console_and_log(f'Recent changes from {start} to {end}')
    seen = set(failed_saves)
    for title in sorted(seen):
        yield pywikibot.Page(site, title)

    changes = site.recentchanges(
        reverse=True, bot=False, namespaces=[ARTICLE_NAMESPACE],
        top_only=True, start=start, end=end,
    )
    for change in changes:
        title = change['title']
        if title not in seen:
            seen.add(title)
            yield pywikibot.Page(site, title)

    # The foreground work is complete, including durable retries for failed saves.
    write_run_time(end)
    if not bot_article_recheck_is_due():
        return

    try:
        with open(RECHECK_CURSOR, encoding='utf-8') as f:
            cursor = json.load(f)
    except FileNotFoundError:
        cursor = {}

    # Finish each batch before checking the budget so a slow batch still advances.
    while time.monotonic() < deadline:
        result = site.simple_request(
            action='query', list='categorymembers', cmtitle=BOT_CREATED_CATEGORY,
            cmnamespace=ARTICLE_NAMESPACE, cmlimit=RECHECK_BATCH_SIZE, **cursor,
        ).submit()
        members = result['query']['categorymembers']
        print_to_console_and_log(f'Bot article recheck batch: {len(members)}')
        for member in members:
            if member['title'] not in seen:
                yield pywikibot.Page(site, member['title'])

        next_cursor = result.get('continue', {})
        if next_cursor and next_cursor == cursor:
            raise RuntimeError('Category continuation did not advance')
        cursor = next_cursor
        with open(RECHECK_CURSOR + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(cursor, f)
        os.replace(RECHECK_CURSOR + '.tmp', RECHECK_CURSOR)
        if not cursor:
            write_bot_article_recheck_time()
            return
    print_to_console_and_log('Recheck time budget reached; resuming next run.')


def log_peak_memory():
    if sys.platform.startswith('linux'):
        import resource
        peak_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print_to_console_and_log(f'Peak process memory: {peak_kib / 1024:.1f} MiB')


def main():
    function_map = {
                    'setNoSourceTag': setNoSourceTag
                   ,'setNoCategoryTag': setNoCategoryTag
                   ,'setNoBacklinkTag': setNoBacklinkTag
                   ,'setNoOutLinkTag': setNoOutLinkTag
                   ,'setNoPicturetag': setNoPicturetag
                   ,'setBotArticleTag': setBotArticleTag
                   ,'setUnreviewedTag': setUnreviewedTag
    }

    print_to_console_and_log('Number of passed arguments: '+str(len(argv)))
    JOB_ID = random_n_digit_integer(year_based_integer())
    print_to_console_and_log('Job ID '+str(JOB_ID))

    last_edited_mode = '-l' in argv[1:]
    run_started_at = pywikibot.Timestamp.now(tz=timezone.utc)
    failed_saves = load_failed_saves()
    if last_edited_mode:
        pool = scheduled_pages(failed_saves, run_started_at)
        pages_in_log = set()
    else:
        reset_recent_log_if_due()
        pages_in_log = set(load_pages_in_log())
        pool = site.allpages(namespace=ARTICLE_NAMESPACE, filterredir=False)

    consecutive_save_failures = 0
    maximum_consecutive_save_failures = 0
    save_attempts = 0
    save_failures_this_run = 0

    with open(RECENT_LOG_FILE,'a',encoding='utf-8') as f:
        for i, page in enumerate(pool, 1):
            if i % 25 == 0:
                log_peak_memory()
            print_to_console_and_log(f'Processing page {i}: {page.title()}')
            if str(page.title()) not in pages_in_log:
                page_title = page.title()
                save_failed = False

                MESSAGE = ""

                if validate_page(page):
                    #print("checking page "+str(i))

                    new_text = page.text

                    for func in function_map.keys():
                        new_text,MESSAGE = function_map[func](page,new_text,MESSAGE)

                    if new_text != page.text:
                        #print("page text has been changed")
                        page.text = new_text
                        if JOB_ID is not None:
                            MESSAGE+=" - "+JOB_ID_MSG_PART.format(JOB_ID)
                        save_attempts += 1
                        try:
                            page.save(MESSAGE)
                            consecutive_save_failures = 0
                        except Exception as error:
                            save_failed = True
                            save_failures_this_run += 1
                            consecutive_save_failures += 1
                            maximum_consecutive_save_failures = max(
                                maximum_consecutive_save_failures,
                                consecutive_save_failures,
                            )
                            failed_saves.add(page_title)
                            write_failed_saves(failed_saves)
                            print_to_console_and_log(
                                f'Failed to save {page_title!r}: {error!r}'
                            )

                if not save_failed and page_title in failed_saves:
                    failed_saves.remove(page_title)
                    write_failed_saves(failed_saves)

                if not last_edited_mode:
                    f.write(page.title()+'\n')

    log_peak_memory()
    print_to_console_and_log(
        f'Save summary: {save_failures_this_run}/{save_attempts} failed; '
        f'{len(failed_saves)} queued for retry'
    )
    if maximum_consecutive_save_failures >= SAVE_FAILURE_ALERT_THRESHOLD:
        raise RuntimeError(
            f'{maximum_consecutive_save_failures} consecutive save attempts '
            f'failed (alert threshold: {SAVE_FAILURE_ALERT_THRESHOLD})'
        )


if __name__ == '__main__':
    # Toolforge runs Linux. Closing the descriptor releases the lock even on OOM.
    with open(os.path.join(local_folder, 'header_task.lock'), 'a') as lock:
        if os.name == 'posix':
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print('Header maintenance already running; skipping this invocation.')
                sys.exit(0)
        with closing(sqlite3.connect(USER_LOG)) as user_db:
            prepare_user_log(user_db, time.time())
            main()
