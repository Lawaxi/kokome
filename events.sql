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
