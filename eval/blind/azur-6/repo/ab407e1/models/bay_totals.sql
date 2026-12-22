SELECT depot, d.region, SUM(s.units) AS pieces FROM parcel_stage AS s JOIN depot_dim AS d ON d.depot=s.depot GROUP BY depot, d.region;
