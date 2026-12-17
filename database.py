import os
import time
from contextlib import contextmanager
import mysql.connector
from mysql.connector import Error
from dotenv import load_dotenv
load_dotenv()

@contextmanager
def database():
    conn=None
    last_error=None
    for attempt in range(3):
        try:
            conn=mysql.connector.connect(host=os.environ['DB_HOST'],port=int(os.getenv('DB_PORT','3306')),user=os.environ['DB_USER'],password=os.environ['DB_PASSWORD'],database=os.environ['DB_DATABASE'],connection_timeout=5,time_zone='+00:00')
            break
        except Error as exc:
            last_error=exc
            if attempt<2: time.sleep(0.25*(attempt+1))
    if conn is None:
        raise last_error
    c=conn.cursor(dictionary=True)
    try:
        yield conn,c
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Error:
            pass
        raise
    finally:
        try:
            c.close()
        except Error:
            pass
        try:
            conn.close()
        except Error:
            pass

def migrate():
    additions={'registration_number':'VARCHAR(80) NULL','sims_id':'VARCHAR(50) NULL','roll_number':'VARCHAR(80) NULL','unique_id':'VARCHAR(36) NULL','person_type':"VARCHAR(30) NOT NULL DEFAULT 'student'",'department':'VARCHAR(100) NULL','designation':'VARCHAR(100) NULL','mobile':'VARCHAR(20) NULL','email':'VARCHAR(254) NULL','gender':'VARCHAR(30) NULL','joining_date':'DATE NULL','residence':"VARCHAR(30) NOT NULL DEFAULT 'day_scholar'",'active':'BOOLEAN NOT NULL DEFAULT TRUE','photo':'MEDIUMTEXT NULL','device_sn':'VARCHAR(50) NULL'}
    with database() as (_,c):
        c.execute('SHOW COLUMNS FROM users')
        existing={r['Field'] for r in c.fetchall()}
        additions['room_number']="VARCHAR(30) NOT NULL DEFAULT ''"
        additions['parent_mobile']="VARCHAR(20) NOT NULL DEFAULT ''"
        additions['mother_mobile']="VARCHAR(20) NOT NULL DEFAULT ''"
        additions['deleted_at']='DATETIME NULL'
        additions['device_pin']='VARCHAR(50) NULL'
        for field,definition in additions.items():
            if field not in existing:
                c.execute(f'ALTER TABLE users ADD COLUMN {field} {definition}')
        if 'railway_student_id' not in existing:
            c.execute('ALTER TABLE users ADD COLUMN railway_student_id INT NULL, ADD UNIQUE INDEX uq_railway_student (railway_student_id)')
        import student_registry
        student_registry.migrate(c)
        c.execute('UPDATE users SET unique_id=UUID() WHERE unique_id IS NULL')
        c.execute('SHOW INDEX FROM users')
        indexes={r['Key_name'] for r in c.fetchall()}
        for field in ['unique_id','registration_number','roll_number','sims_id']:
            if 'uq_'+field not in indexes:
                c.execute(f'ALTER TABLE users ADD UNIQUE INDEX uq_{field} ({field})')
        c.execute("UPDATE users SET sims_id=CONCAT('SIMS',LPAD(id,6,'0')) WHERE sims_id IS NULL")
        c.execute("""CREATE TABLE IF NOT EXISTS devices(serial VARCHAR(50) PRIMARY KEY,last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("SHOW COLUMNS FROM devices LIKE 'nickname'")
        if not c.fetchone():
            c.execute("ALTER TABLE devices ADD COLUMN nickname VARCHAR(80) NOT NULL DEFAULT ''")
        c.execute("""CREATE TABLE IF NOT EXISTS device_commands(id INT AUTO_INCREMENT PRIMARY KEY,user_id VARCHAR(50) NOT NULL,device_sn VARCHAR(50) NOT NULL,command TEXT NOT NULL,state VARCHAR(20) DEFAULT 'pending',result VARCHAR(100),created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,sent_at TIMESTAMP NULL,INDEX device_pending(device_sn,state))""")
        c.execute("INSERT IGNORE INTO devices(serial,last_seen) SELECT device_sn,MAX(created_at) FROM attendance_logs WHERE device_sn IS NOT NULL AND device_sn<>'' GROUP BY device_sn")
        c.execute("SHOW COLUMNS FROM devices LIKE 'attendance_mode'")
        if not c.fetchone():
            c.execute("ALTER TABLE devices ADD COLUMN attendance_mode VARCHAR(20) NOT NULL DEFAULT 'device_status'")
        c.execute("SHOW COLUMNS FROM devices LIKE 'last_poll_at'")
        if not c.fetchone():
            c.execute("ALTER TABLE devices ADD COLUMN last_poll_at DATETIME NULL")
        c.execute("SHOW COLUMNS FROM devices LIKE 'template_sync_enabled'")
        if not c.fetchone():
            c.execute("ALTER TABLE devices ADD COLUMN template_sync_enabled BOOLEAN NOT NULL DEFAULT FALSE")
        c.execute("SHOW COLUMNS FROM devices LIKE 'template_sync_checked_at'")
        if not c.fetchone():
            c.execute("ALTER TABLE devices ADD COLUMN template_sync_checked_at DATETIME NULL")
        c.execute('SHOW COLUMNS FROM device_commands')
        columns={r['Field'] for r in c.fetchall()}
        if 'kind' not in columns:
            c.execute("ALTER TABLE device_commands ADD COLUMN kind VARCHAR(20) NOT NULL DEFAULT 'userinfo'")
        if 'finger_id' not in columns:
            c.execute("ALTER TABLE device_commands ADD COLUMN finger_id INT NULL")
        if 'expires_at' not in columns:
            c.execute("ALTER TABLE device_commands ADD COLUMN expires_at DATETIME NULL")
        c.execute('''CREATE TABLE IF NOT EXISTS fingerprint_templates (
            user_id VARCHAR(50) NOT NULL,device_sn VARCHAR(50) NOT NULL,finger_id INT NOT NULL,
            template_index INT NOT NULL DEFAULT 0,format_name VARCHAR(20) NOT NULL,
            algorithm_version VARCHAR(40),encrypted_template MEDIUMBLOB NOT NULL,
            received_at DATETIME NOT NULL,PRIMARY KEY(user_id,device_sn,finger_id,template_index,format_name))''')
        c.execute('CREATE TABLE IF NOT EXISTS admin_sessions(token_hash CHAR(64) PRIMARY KEY,expires_at DATETIME NOT NULL)')
        c.execute('''CREATE TABLE IF NOT EXISTS user_device_access (
            user_id VARCHAR(50) NOT NULL,device_sn VARCHAR(50) NOT NULL,
            PRIMARY KEY(user_id,device_sn))''')
        c.execute('''CREATE TABLE IF NOT EXISTS device_pin_aliases (
            pin VARCHAR(50) PRIMARY KEY,user_id VARCHAR(50) NOT NULL,INDEX alias_user(user_id))''')
        c.execute('CREATE TABLE IF NOT EXISTS login_attempts(address VARCHAR(100) PRIMARY KEY,failures INT DEFAULT 0,started_at DATETIME NOT NULL)')
        c.execute('''CREATE TABLE IF NOT EXISTS biometric_pin_sequence (
            id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY) AUTO_INCREMENT=100000000''')
        c.execute("SELECT AUTO_INCREMENT FROM information_schema.tables WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='biometric_pin_sequence'")
        sequence=c.fetchone()
        if sequence and (sequence['AUTO_INCREMENT'] or 0)<100000000:
            c.execute('ALTER TABLE biometric_pin_sequence AUTO_INCREMENT=100000000')
        c.execute('SHOW INDEX FROM attendance_logs')
        log_indexes={r['Key_name'] for r in c.fetchall()}
        c.execute("SHOW COLUMNS FROM attendance_logs LIKE 'event_type'")
        if not c.fetchone():
            c.execute('ALTER TABLE attendance_logs ADD COLUMN event_type VARCHAR(30) NULL')
        if 'idx_punch_time' not in log_indexes:
            c.execute('ALTER TABLE attendance_logs ADD INDEX idx_punch_time (punch_time)')
if __name__=='__main__':
    migrate()
    print('Registration schema ready. Existing records preserved.')
