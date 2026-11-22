ALTER PROCEDURE usp_RptCurrentStock
	@user_id	AS VARCHAR(20)	= '',
	@distributorCode		AS VARCHAR(10),
	@FDate					AS VARCHAR(35) = '',
	@TDate					AS VARCHAR(35) = ''
AS
--*/
SET NOCOUNT ON
SET ANSI_WARNINGS ON
SET ANSI_NULLS ON
/*
--exec usp_RptCurrentStock '25924', '25924', '2022-05-01', '2022-05-10'
DECLARE
	@user_id	AS VARCHAR(20),
	@distributorCode		AS VARCHAR(3),
	@FDate			AS VARCHAR(35),
	@TDate			AS VARCHAR(35)

SET @user_id				= '25924'
SET @distributorCode		= ''
SET @FDate					= ''
SET	@TDate					= ''
--*/

CREATE TABLE #territory
(
	[Code] [VARCHAR] (10)
)

CREATE TABLE #dist 
(
	[DistributorCode] [VARCHAR] (10)
)

IF ((SELECT COUNT(territory_code) 
	FROM user_territory
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #territory
		SELECT territory_code
		FROM user_territory
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #territory
		SELECT TerritoryCode	
		FROM Territory
	END


IF ((SELECT COUNT(distributor_code) 
	FROM user_distributor
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #dist
		SELECT distributor_code
		FROM user_distributor
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #dist
		SELECT d.distributorcode
		FROM Distributor d
			INNER JOIN #territory t
				ON d.TerritoryCode = t.Code
	END

CREATE TABLE #location
(
	[distributorcode]	[varchar] (10),
	[locationcode]	[varchar] (10),
	[locationname]	[varchar] (100)
)
INSERT INTO #location
SELECT DISTINCT d.DistributorCode, l.locationcode, l.locationname
FROM [192.168.100.171].[SDMSMirror].[dbo].Location l
	INNER JOIN [192.168.100.171].[SDMSMirror].[dbo].CustomerLocation cl
		ON l.LocationCode = cl.LocationCode
	INNER JOIN DistributorHygieneMapping dm
		ON cl.customercode = dm.HygieneCode
	INNER JOIN Distributor d		
		ON dm.DistributorCode = d.CustomerCodePrimary
	INNER JOIN #dist ud
		ON d.DistributorCode = ud.DistributorCode
WHERE cl.business = 'K'

DECLARE
	@DayPassed		AS INT

IF @FDate = '' SET @FDate = CAST(CAST(YEAR(GETDATE()) AS VARCHAR(4))+ '-'+
							CAST(MONTH(GETDATE()) AS VARCHAR(2))+'-01' AS DATETIME)

IF @TDate = '' SET @TDate = CAST(LEFT(GETDATE(), 11) AS DATETIME)

SELECT @DayPassed = 1

SELECT @DayPassed = DATEDIFF(DAY, CAST(YEAR(GETDATE()) AS VARCHAR(4))+ '-'+
						CAST(MONTH(GETDATE()) AS VARCHAR(2))+'-01', GETDATE())+1

SELECT oim.DistributorCode, oid.ProductCode, SUM(oid.DeliveryQty) AS TotalSales
INTO #sale
FROM OrderInvoiceMaster oim
	INNER JOIN OrderInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN #dist ud
		ON oim.DistributorCode = ud.DistributorCode
WHERE (@distributorCode = '' OR oim.DistributorCode = @distributorCode)
	AND oim.OrderDate BETWEEN @FDate AND @TDate
	AND oim.Delivered = 1
	AND oid.DeliveryQty > 0	
GROUP BY oim.DistributorCode, oid.ProductCode

			
SELECT ISNULL(sb.region, '') AS division, ISNULL(sb.zone, '') AS zone, 
	ISNULL(l.locationcode, '') AS locationcode, ISNULL(l.locationname, '')  AS locationname,
	ISNULL(t.territoryname, '') AS territory, d.distributorcode, d.distributorname,
	p.brandcode, p.brandname AS brand,  p.productcategory, ISNULL(p.categoryname, '') AS category, 
	p.productcode, p.productname, p.unitprice+p.vat AS unitprice, ISNULL(s.stockqnty, 0) AS stockqnty, 
	CAST(((p.unitprice+p.vat) * ISNULL(s.stockqnty, 0))  AS NUMERIC(18, 2)) AS stockvalue,
	CAST((CASE WHEN ts.TotalSales IS NULL THEN 0 ELSE (ts.TotalSales/@DayPassed) END) AS NUMERIC(18, 2)) AS avgdailysales, 
	CAST((CASE WHEN ts.TotalSales IS NULL THEN 0 ELSE ISNULL(s.stockqnty, 0)/(ts.TotalSales/@DayPassed) END)  AS NUMERIC(18, 2)) AS stockdays,
	ISNULL(dm.CreditCode, '') AS creditcode
INTO #cs	
FROM DBStock s		
	INNER JOIN (
		SELECT p.brandcode, pb.brandname, p.productcategory, pc.categoryname,
			p.productcode, p.productname, p.unitprice, p.vat
		FROM Product p	
			INNER JOIN ProdBrand pb
				ON p.BrandCode = pb.BrandCode
			LEFT JOIN ProdCategory pc
				ON P.ProductCategory = PC.CategoryCode
	) p ON s.ProductCode = p.ProductCode
	INNER JOIN Distributor d
		ON s.distributorcode = d.distributorcode 	
	LEFT JOIN DistributorHygieneMapping dm
		ON d.DistributorCode = dm.DistributorCode	
	INNER JOIN #dist ud
		ON d.DistributorCode = ud.DistributorCode						
	LEFT JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	LEFT JOIN #sale ts
		ON d.DistributorCode = ts.DistributorCode
			AND p.ProductCode = ts.ProductCode
	LEFT JOIN v_srbasic sb
		ON d.TerritoryCode = sb.ttycode
	LEFT JOIN #location l
		ON s.distributorcode = l.distributorcode	
WHERE d.Active = 'Y' 
	AND (@distributorCode = '' OR d.DistributorCode = @distributorCode)

SELECT cs.*
FROM #cs cs
ORDER BY cs.territory, cs.distributorcode, cs.productcode , cs.stockqnty

SELECT '8' AS [Division], '8' AS [Zone], '6' AS [Location Code], '6' AS [Location],
	'16' AS [Territory], '10' AS [Distributor Code], '25' AS [Distributor Name], 
	'31' AS [Brand Code], '31' AS [Brand], '10' AS [Category Code], '31' AS [Category], 
	'12' AS [SKU Code], '38' AS [SKU Name], '14' AS [Unit Price (DP)],
	'12' AS [Stock in Pcs], '12' AS [Stock Value], '15' AS [Avg. Daily Sales],
	'12' AS [Stock Days], '10' AS [Extend Code]

DROP TABLE #sale
DROP TABLE #cs
DROP TABLE #dist
DROP TABLE #location
DROP TABLE #territory