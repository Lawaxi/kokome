CREATE TABLE IF NOT EXISTS accounts (
 id INT UNSIGNED PRIMARY KEY AUTO_INCREMENT,
 username VARCHAR(64) NOT NULL UNIQUE, email VARCHAR(200) NOT NULL UNIQUE,
 nickname VARCHAR(64) NOT NULL, avatar VARCHAR(800) NOT NULL DEFAULT '',
 password_hash VARCHAR(255) NOT NULL, role ENUM('owner','admin','user') NOT NULL,
 extra JSON NOT NULL, enabled BOOLEAN NOT NULL DEFAULT TRUE, auth_version INT NOT NULL DEFAULT 1,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS categories (
 code VARCHAR(48) PRIMARY KEY, label VARCHAR(48) UNIQUE NOT NULL,
 color CHAR(7) NOT NULL, position INT NOT NULL DEFAULT 10
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT IGNORE INTO categories(code,label,color,position) VALUES
 ('rehearsal','直播排练','#9267bd',1),
 ('street_performance','路演直播','#c36886',2),
 ('solo_qianqian','千千个播','#2886a2',3),
 ('solo_moli','茉莉个播','#9e7315',4),
 ('solo_ahua','阿花个播','#27805d',5),
 ('solo_dengdeng','等等个播','#c34d61',6);
CREATE TABLE IF NOT EXISTS videos (
 bvid CHAR(12) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 title VARCHAR(250) NOT NULL DEFAULT '', live_date DATE, start_time TIME,
 participants JSON NOT NULL, has_other BOOLEAN, mc_topic TEXT, special_topics JSON NOT NULL,
 notes TEXT NOT NULL, parts JSON NOT NULL, danmaku JSON NOT NULL,
 revision INT NOT NULL DEFAULT 1, INDEX(live_date,start_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS video_categories (
 bvid CHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, code VARCHAR(48) NOT NULL, position INT NOT NULL,
 PRIMARY KEY(bvid,code), FOREIGN KEY (bvid) REFERENCES videos(bvid), FOREIGN KEY(code) REFERENCES categories(code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS subtitle_sets (
 id BIGINT PRIMARY KEY AUTO_INCREMENT,set_id VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
 bvid CHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, engine VARCHAR(200) NOT NULL,
 status ENUM('complete','failed') NOT NULL, details JSON NOT NULL, source_hash CHAR(64) NOT NULL,
 uploaded_by INT UNSIGNED NOT NULL, uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(bvid) REFERENCES videos(bvid), FOREIGN KEY(uploaded_by) REFERENCES accounts(id), INDEX(bvid,status,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS subtitles (
 id BIGINT PRIMARY KEY AUTO_INCREMENT, track BIGINT NOT NULL, page INT NOT NULL, seq INT NOT NULL,
 start_sec DOUBLE NOT NULL,end_sec DOUBLE NOT NULL,content TEXT NOT NULL,
 speakers JSON NOT NULL, recognition JSON NOT NULL, raw_content TEXT, revision INT NOT NULL DEFAULT 1,
 FOREIGN KEY(track) REFERENCES subtitle_sets(id), UNIQUE(track,page,seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS edit_history (
 id BIGINT PRIMARY KEY AUTO_INCREMENT, account_id INT UNSIGNED NOT NULL,
 bvid CHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, target ENUM('subtitle','danmaku') NOT NULL,
 target_id VARCHAR(120) NOT NULL, before_edit JSON NOT NULL, after_edit JSON NOT NULL,
 edited_at DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3),
 INDEX(edited_at), INDEX(bvid,target,target_id), FOREIGN KEY(account_id) REFERENCES accounts(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS rate_limits (
 bucket CHAR(64) PRIMARY KEY, hits INT NOT NULL, ending BIGINT NOT NULL, INDEX(ending)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS events (
 id VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 event_date DATE NOT NULL,
 event_level ENUM('major','minor') NOT NULL,
 title VARCHAR(300) NOT NULL,
 place VARCHAR(200) NOT NULL DEFAULT '',
 members JSON NOT NULL,
 links JSON NOT NULL,
 INDEX(event_date,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
