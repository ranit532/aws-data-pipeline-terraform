-- Daily trending summary per region (latest 30 days present in the data)
SELECT region, trending_date_parsed, total_videos, total_views, avg_engagement_rate, unique_channels
FROM trending_analytics
ORDER BY trending_date_parsed DESC, region
LIMIT 120;
