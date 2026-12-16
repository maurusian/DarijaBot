import pywikibot
from pywikibot import Family
import random
from time import sleep
#from params import MONTHS no longer in use
from datetime import datetime, timezone
from sys import argv
import os, json
import traceback
from pathlib import Path
from welcome_history import WelcomeHistory, checkpoint_start, runtime_dir, save_checkpoint
#from arywikibotlib import getOnlyArticles

global_param_file = "ميدياويكي:پاراميطرات عامة.json"

folder_name = ""

print("local path:",os.getcwd())
print("script path:",os.path.dirname(__file__))
print("script name:",os.path.basename(__file__))

local_folder = os.path.dirname(__file__) #os.getcwd()

site = None

def read_json(site):
    json_params = pywikibot.Page(site,global_param_file)

    jason = json.loads(json_params.text)

    return jason

MONTHS = []

ADMIN_LIST = ["Ideophagous","Reda benkhadra","Anass Sedrati"]

ACCT_WELCOME_TAG = "{{ترحيب جديد|{admin}|sign=[[مستخدم:{admin}|{admin}]] ([[نقاش المستخدم:{admin}|نقاش]]){time}}}"
IP_WELCOME_TAG = "{{ترحيب أي پي|{admin}|sign=[[مستخدم:{admin}|{admin}]] ([[نقاش المستخدم:{admin}|نقاش]]){time}}}"

ACCT_SAVE_MESSAGE = "ترحيب ب خدايمي"
IP_SAVE_MESSAGE = "ترحيب ب أيپي"

ARTICLE_NAMESPACE = 0

DATE_FORMAT = "%Y-%m-%d %H:%M"

TMS_DATE_FORMAT = "%Y-%m-%d %H:%M"

ARY_CRE_DATE_STR = "2020-07-10 00:00"

OLD_DATE_STR = "2001-01-01 00:00"

OLD_DATE = datetime.strptime(OLD_DATE_STR,DATE_FORMAT)

PROBABLE_LANGS_FOR_MOROCCAN_USERS = ["shi","en","simple","fr","ar","de","nl","ja","zh","it","es","pt","sv","ru","pl"]

IGNORE_LIST = ["Mirji"]

NEWUSER_COUNT_LIMIT = 500

#EARLIEST_TIME = datetime.strptime("2000-01-01 00:00",DATE_FORMAT)

NAMESPACES = {0:'Articles'
             ,1:'Article discussions'
             ,2:'Users'
             ,3:'User discussions'
             ,4:'Project'
             ,5:'Project discussion'
             ,6:'File'
             ,7:'File discussion'
             ,8:'Mediawiki'
             ,9:'Mediawiki discussion'
             ,10:'Template'
             ,11:'Template discussion'
             ,12:'Help'
             ,13:'Help discussion'
             ,14:'Categories'
             ,15:'Category discussion'
             ,828:'Module'
             ,829:'Module discussion'
             ,'any':'any'
             }

def get_random_admin():
    seed = int(datetime.now().strftime("%H%M%S%f"))
    random.seed(seed)
    return ADMIN_LIST[random.randint(0,len(ADMIN_LIST)-1)]


def get_time_string():
    raw_time = pywikibot.Timestamp.now(tz=timezone.utc)
    #utc_time = datetime.now(tz=timezone.utc)
    raw_time_parts = str(raw_time).split('T')
    date_parts = raw_time_parts[0].split('-')
    return " "+raw_time_parts[1][:-4]+"، "+date_parts[2]+" "+MONTHS[int(date_parts[1])-1]["ary_name"]+" "+date_parts[0]+" (UTC)"

def validate_user(user):
    username = user.username
    if username in IGNORE_LIST:
        return False
    time = ARY_CRE_DATE_STR
    #time = get_last_run_datetime()
    last_date = datetime.strptime(ARY_CRE_DATE_STR,DATE_FORMAT)
    #reg_date = datetime.strptime(user['registration'].replace('T',' ').replace('Z','')[:-3],TMS_DATE_FORMAT)
    reg_date = get_users_oldest_registration_date(username,datetime.strptime(user['registration'].replace('T',' ').replace('Z','')[:-3],TMS_DATE_FORMAT))
    #print(reg_date > last_date)
    user_acct = pywikibot.User(site,username)
    user_talk_page = user_acct.getUserTalkPage()
    #print(user_talk_page)
    if 'bot' not in user.groups() and user_talk_page.text == '' and not user_acct.getUserTalkPage().exists():
        return reg_date > last_date
    return False

from pywikibot import pagegenerators as pg

def get_new_users(site, limit):
    """
    Get a list of new users who created their accounts on the specified wiki site.

    :param site: The wiki site to get new users from
    :type site: pywikibot.site.BaseSite
    :param limit: The maximum number of new users to retrieve (default is 100)
    :type limit: int
    :return: A list of new users
    :rtype: list[pywikibot.User]
    """
    new_users = []

    # Retrieve new users using a logevent generator
    generator = pg.LogeventsPageGenerator(site=site, logtype='newusers', total=limit)
    for entry in generator:
        #print(entry)
        #user = entry.user()
        new_users.append(entry)

    return new_users

def get_users_oldest_registration_date(username,ary_reg_date):
    reg_date = ary_reg_date
    #family = Family.load('wikipedia')
    #lang_codes = family.alphabetic_revised

    found = False
    for lang in PROBABLE_LANGS_FOR_MOROCCAN_USERS:        
        
        site_lang = pywikibot.Site(lang, "wikipedia")
        try:
            user_acct = pywikibot.User(site_lang,username)
            if user_acct.exists() and user_acct.registration() is not None:
                if user_acct.registration() < reg_date:
                    reg_date = user_acct.registration()
                    found = True
        except AttributeError:
            print("AttributeError: "+traceback.format_exc())

    if not found:
        return OLD_DATE
    return reg_date



def retry_read(operation):
    for delay in (10, 30, 60):
        try:
            return operation()
        except pywikibot.exceptions.ServerError as error:
            print(f'{error}. Retrying read in {delay}s', flush=True)
            sleep(delay)
    return operation()


def prepare_welcome(name, new_account):
    user = pywikibot.User(site, name)
    if new_account and 'bot' in user.groups():
        return None
    talk = user.getUserTalkPage()
    if new_account:
        if talk.text:
            return None
    elif talk.text or talk.exists():
        if set(talk.contributors()) != {'MenoBot'}:
            return None
    registered = new_account or user.isRegistered()
    template = ACCT_WELCOME_TAG if registered else IP_WELCOME_TAG
    talk.text = template.replace('{admin}', get_random_admin()).replace('{time}', get_time_string())
    return talk, ACCT_SAVE_MESSAGE if registered else IP_SAVE_MESSAGE


class WelcomeRun:
    def __init__(self, runtime):
        self.runtime = runtime
        self.history = WelcomeHistory(Path(local_folder), runtime)
        self.queue = runtime / 'pending_welcomes.json'
        self.pending = json.loads(self.queue.read_text(encoding='utf-8')) if self.queue.exists() else {}
        self.seen = set()
        self.streak = 0

    def persist(self):
        temp = self.queue.with_suffix('.tmp')
        temp.write_text(json.dumps(self.pending, ensure_ascii=False), encoding='utf-8')
        temp.replace(self.queue)

    def visit(self, name, new_account=False):
        if not name or name in self.history:
            if name in self.pending:
                del self.pending[name]
                self.persist()
            return
        if name in self.seen:
            return
        self.seen.add(name)
        try:
            prepared = retry_read(lambda: prepare_welcome(name, new_account))
            if prepared:
                talk, summary = prepared
                # A failed response may still mean the edit succeeded. Recheck next run.
                talk.save(summary)
                self.history.record(name)
        except pywikibot.exceptions.InvalidTitleError:
            print(f'Skipping invalid username {name!r}')
        except Exception as error:
            self.pending[name] = new_account
            self.persist()
            self.streak += 1
            print(f'Queued {name!r} for retry: {error!r}', flush=True)
            if self.streak >= 3:
                raise RuntimeError('Three consecutive welcome failures') from error
            return
        self.streak = 0
        if name in self.pending:
            del self.pending[name]
            self.persist()

    def recent(self, end):
        start = checkpoint_start(Path(local_folder), self.runtime, end)
        start = pywikibot.Timestamp.fromtimestamp(start.timestamp(), timezone.utc)
        print(f'Recent editors from {start} to {end}', flush=True)
        changes = site.recentchanges(reverse=True, bot=False, changetype='edit|new',
                                     start=start, end=end)
        for index, change in enumerate(changes, 1):
            self.visit(change.get('user'))
            if index % 25 == 0:
                # Replay the boundary second to include timestamp ties.
                stamp = pywikibot.Timestamp.fromISOformat(str(change['timestamp']))
                save_checkpoint(self.runtime, stamp.replace(tzinfo=timezone.utc))
        save_checkpoint(self.runtime, end)

    def contributors(self, args):
        namespaces = [int(ns) for ns in args[1:]] if args[0] == '-a' and len(args) > 1 else [0]
        for ns in namespaces:
            for page in site.allpages(namespace=ns):
                try:
                    names = retry_read(lambda: list(page.contributors()))
                except pywikibot.exceptions.NoPageError:
                    continue
                for name in names:
                    self.visit(name)

    def execute(self, args):
        failed = False
        try:
            for name, new_account in list(self.pending.items()):
                self.visit(name, new_account)
        except Exception:
            failed = True
            traceback.print_exc()

        self.streak = 0
        try:
            if args and args[0] == '-l':
                end = pywikibot.Timestamp.now(tz=timezone.utc)
                retry_read(lambda: self.recent(end))
            elif args:
                self.contributors(args)
        except Exception:
            failed = True
            traceback.print_exc()

        self.streak = 0
        try:
            accounts = retry_read(lambda: get_new_users(site, NEWUSER_COUNT_LIMIT))
            for user in accounts:
                self.visit(user.username, new_account=True)
        except Exception:
            failed = True
            traceback.print_exc()
        print(f'T16 complete. Pending welcomes: {len(self.pending)}')
        if failed:
            raise RuntimeError('T16 phase failed. See preceding traceback.')


def main():
    global site, MONTHS
    runtime = runtime_dir()
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / 'welcome.lock').open('a') as lock:
        if os.name == 'posix':
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print('T16 already running')
                return
        site = retry_read(pywikibot.Site)
        MONTHS = retry_read(lambda: read_json(site))['MONTHS']
        args = argv[1:] if argv[1:2] in (['-l'], ['-a']) else argv[3:]
        WelcomeRun(runtime).execute(args)


if __name__ == '__main__':
    main()
