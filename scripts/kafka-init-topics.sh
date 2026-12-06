#!/bin/bash
echo "Waiting 8s for Kafka to be ready..."
sleep 8
for topic in simulation.jobs.created simulation.jobs.progress simulation.jobs.completed simulation.jobs.failed market.data.ingest alpha.metrics; do
  echo "Creating topic: $topic"
  /opt/kafka/bin/kafka-topics.sh --create --bootstrap-server kafka:9092 --topic "$topic" --partitions 8 --replication-factor 1 --if-not-exists 2>/dev/null || echo "Topic $topic already exists or error"
done
echo "Listing all topics:"
/opt/kafka/bin/kafka-topics.sh --list --bootstrap-server kafka:9092
